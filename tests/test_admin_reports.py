"""Offline tests for lambdas/admin_reports and the log lines it reads.
No credentials or AWS calls. Run: python3 -m pytest -q tests/test_admin_reports.py"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
ENV = {'INGESTION_LOG_GROUP': '/aws/lambda/ingest', 'QUERY_LOG_GROUP': '/aws/lambda/query',
       'DOCUMENTS_LOG_GROUP': '/aws/lambda/documents'}
UUID = '0123456789abcdef0123456789abcdef0123'  # 36 characters


def load(rel, name, **env):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'boto3': SimpleNamespace(client=Mock(return_value=Mock()))}), \
         patch.dict(os.environ, env):
        spec.loader.exec_module(module)
    return module


def ev(ts, message):
    return {'timestamp': ts, 'message': message + '\n'}


def make_reports(events_by_group, **env):
    api = load('lambdas/admin_reports/lambda_function.py', 'admin_reports_under_test', **{**ENV, **env})
    api.logs = Mock()
    api.logs.filter_log_events.side_effect = lambda **kw: {'events': events_by_group.get(kw['logGroupName'], [])}
    return api


def call(api, path, method='GET', days=None):
    event = {'rawPath': path, 'requestContext': {'http': {'method': method}}}
    if days is not None:
        event['queryStringParameters'] = {'days': str(days)}
    r = api.lambda_handler(event, None)
    return r['statusCode'], (json.loads(r['body']) if r['body'] else None)


class ReportRouteTests(unittest.TestCase):
    def test_failed_ingestions(self):
        api = make_reports({'/aws/lambda/ingest': [
            ev(1764800000000, f'FAILED processing {UUID}-rules.pdf'),
            ev(1764900000000, f'No text extracted from {UUID}-scan.pdf, skipping.'),
        ]})
        status, body = call(api, '/admin/failed-ingestions')
        self.assertEqual(status, 200)
        self.assertEqual(body['count'], 2)
        self.assertEqual([i['document'] for i in body['items']], ['scan.pdf', 'rules.pdf'])  # newest first
        self.assertEqual([i['status'] for i in body['items']], ['skipped', 'error'])
        kw = api.logs.filter_log_events.call_args.kwargs
        self.assertEqual(kw['logGroupName'], '/aws/lambda/ingest')
        self.assertIn('FAILED processing', kw['filterPattern'])

    def test_unanswered_questions_counts_reasons(self):
        api = make_reports({'/aws/lambda/query': [
            ev(1000, 'UNANSWERED {"reason": "no_results", "question": "Where is the gym?"}'),
            ev(2000, 'UNANSWERED {"reason": "blocked_question", "policies": ["topicPolicy"], '
                  '"blockedBy": "Helping a student cheat", "question": "exam answers pls"}'),
            ev(3000, 'UNANSWERED not json'),
        ]})
        status, body = call(api, '/admin/unanswered-questions')
        self.assertEqual(status, 200)
        self.assertEqual(body['count'], 2)
        self.assertEqual(body['byReason'], {'no_results': 1, 'blocked_question': 1})
        self.assertEqual(body['items'][0]['blockedBy'], 'Helping a student cheat')

    def test_audit_logs_merge_uploads_and_deletes(self):
        api = make_reports({
            '/aws/lambda/ingest': [ev(10000, f'Processing s3://raw-bucket/{UUID}-fees.docx')],
            '/aws/lambda/documents': [ev(20000, f'AUDIT {{"action": "delete", "key": "{UUID}-old.pdf", "vectorsDeleted": 12}}')],
        })
        status, body = call(api, '/admin/audit-logs')
        self.assertEqual(status, 200)
        self.assertEqual([(i['action'], i['document']) for i in body['items']],
                         [('delete', 'old.pdf'), ('upload', 'fees.docx')])
        self.assertEqual(body['items'][0]['vectorsDeleted'], 12)

    def test_days_parameter_is_clamped(self):
        api = make_reports({})
        self.assertEqual(call(api, '/admin/audit-logs', days=500)[1]['days'], 90)
        self.assertEqual(call(api, '/admin/audit-logs', days=7)[1]['days'], 7)
        self.assertEqual(call(api, '/admin/audit-logs')[1]['days'], 30)

    def test_pagination_follows_next_token(self):
        api = make_reports({})
        pages = [{'events': [ev(1, f'FAILED processing {UUID}-a.pdf')], 'nextToken': 't'},
                 {'events': [ev(2, f'FAILED processing {UUID}-b.pdf')]}]
        api.logs.filter_log_events.side_effect = lambda **kw: pages.pop(0)
        self.assertEqual(call(api, '/admin/failed-ingestions')[1]['count'], 2)

    def test_unknown_route_and_method(self):
        api = make_reports({})
        self.assertEqual(call(api, '/admin/nope')[0], 404)
        self.assertEqual(call(api, '/admin/audit-logs', method='POST')[0], 405)
        self.assertEqual(call(api, '/admin/audit-logs', method='OPTIONS')[0], 204)

    def test_log_errors_return_502_without_details(self):
        api = make_reports({})
        api.logs.filter_log_events.side_effect = RuntimeError('AccessDenied for arn:aws:secret')
        with contextlib.redirect_stdout(io.StringIO()):
            status, body = call(api, '/admin/unanswered-questions')
        self.assertEqual(status, 502)
        self.assertNotIn('arn', json.dumps(body))

    def test_missing_log_group_setting_is_an_error(self):
        api = make_reports({}, QUERY_LOG_GROUP='')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(call(api, '/admin/unanswered-questions')[0], 502)

    def test_cors_allows_admin_token_header(self):
        api = make_reports({})
        r = api.lambda_handler({'rawPath': '/admin/audit-logs', 'requestContext': {'http': {'method': 'GET'}}}, None)
        self.assertIn('X-Admin-Token', r['headers']['Access-Control-Allow-Headers'])


class QueryUnansweredLogTests(unittest.TestCase):
    def query(self, **env):
        return load('lambdas/query/lambda_function.py', 'query_unanswered_under_test',
                    VECTOR_BUCKET_NAME='b', VECTOR_INDEX_NAME='i', GUARDRAIL_ID='g',
                    GUARDRAIL_VERSION='1', **env)

    def logged(self, api, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            api._log_unanswered(*args)
        line = out.getvalue().strip()
        self.assertTrue(line.startswith('UNANSWERED '))
        return json.loads(line[len('UNANSWERED '):])

    def test_line_is_readable_by_report(self):
        api = self.query()
        data = self.logged(api, 'blocked_question', 'cheating penalty?', {'topicPolicy'}, 'Cheating')
        self.assertEqual(data, {'reason': 'blocked_question', 'policies': ['topicPolicy'],
                                'blockedBy': 'Cheating', 'question': 'cheating penalty?'})

    def test_personal_info_questions_are_not_logged(self):
        api = self.query()
        data = self.logged(api, 'blocked_question', 'my card is 4111...', {'sensitiveInformationPolicy'})
        self.assertNotIn('question', data)

    def test_question_text_can_be_turned_off(self):
        api = self.query(LOG_UNANSWERED_QUESTIONS='0')
        self.assertNotIn('question', self.logged(api, 'no_results', 'Where is the gym?'))

    def test_long_question_is_truncated(self):
        api = self.query()
        self.assertEqual(len(self.logged(api, 'no_results', 'x' * 900)['question']), 300)


class DocumentsAuditLineTests(unittest.TestCase):
    def test_delete_writes_audit_line(self):
        api = load('lambdas/documents/lambda_function.py', 'documents_under_test',
                   RAW_BUCKET_NAME='raw', VECTOR_BUCKET_NAME='b', VECTOR_INDEX_NAME='i')
        api._find_vector_keys_for_document = lambda key: ['v1', 'v2']
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            r = api._delete_document({'queryStringParameters': {'key': f'{UUID}-old.pdf'}})
        self.assertEqual(r['statusCode'], 200)
        line = [l for l in out.getvalue().splitlines() if l.startswith('AUDIT ')][0]
        self.assertEqual(json.loads(line[6:]), {'action': 'delete', 'key': f'{UUID}-old.pdf', 'vectorsDeleted': 2})


if __name__ == '__main__':
    unittest.main()
