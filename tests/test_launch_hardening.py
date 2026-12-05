"""Offline tests for the launch-hardening changes: upload validation, the admin
authorizer, GET /feedback, and the ALLOWED_ORIGINS CORS setting.
No credentials or AWS calls. Run: python3 -m pytest -q tests/test_launch_hardening.py"""
from decimal import Decimal
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(rel, name, **env):
    """Import a Lambda file with boto3 replaced by mocks."""
    fake_boto3 = SimpleNamespace(client=Mock(return_value=Mock()), resource=Mock(return_value=Mock()))
    fake_botocore = SimpleNamespace(config=SimpleNamespace(Config=Mock()))
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'boto3': fake_boto3, 'botocore': fake_botocore,
                                  'botocore.config': fake_botocore.config}), \
         patch.dict(os.environ, env, clear=False):
        spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Upload URL
# ---------------------------------------------------------------------------
class UploadTests(unittest.TestCase):
    def setUp(self):
        self.api = load('lambdas/upload/lambda_function.py', 'upload_under_test',
                        RAW_BUCKET_NAME='raw-bucket', MAX_UPLOAD_MB='1', ALLOWED_ORIGINS='*')
        self.api.s3_client = Mock()
        self.api.s3_client.generate_presigned_url.return_value = 'https://signed.example/put'

    def call(self, **params):
        r = self.api.lambda_handler({'queryStringParameters': params}, None)
        return r['statusCode'], json.loads(r['body']), r

    def test_pdf_is_signed_with_type_and_length(self):
        status, body, _ = self.call(filename='Enrollment Policy.pdf', contentType='application/pdf', size='2048')
        self.assertEqual(status, 200)
        self.assertEqual(body['uploadUrl'], 'https://signed.example/put')
        self.assertTrue(body['key'].endswith('-Enrollment Policy.pdf'))
        self.assertEqual(body['key'][36], '-')  # 36-char UUID prefix the other Lambdas strip
        params = self.api.s3_client.generate_presigned_url.call_args.kwargs['Params']
        self.assertEqual(params['Bucket'], 'raw-bucket')
        self.assertEqual(params['ContentType'], 'application/pdf')
        self.assertEqual(params['ContentLength'], 2048)

    def test_blank_browser_type_becomes_the_extension_type(self):
        status, body, _ = self.call(filename='notes.docx', contentType='')
        self.assertEqual(status, 200)
        self.assertEqual(body['contentType'],
                         'application/vnd.openxmlformats-officedocument.wordprocessingml.document')

    def test_rejects_unsupported_extension(self):
        for name in ('payload.exe', 'page.html', 'sheet.xlsx', 'noext'):
            status, body, _ = self.call(filename=name)
            self.assertEqual(status, 400, name)
            self.assertIn('Unsupported file type', body['error'])
        self.api.s3_client.generate_presigned_url.assert_not_called()

    def test_rejects_mismatched_type_and_bad_sizes(self):
        self.assertEqual(self.call(filename='a.pdf', contentType='text/html')[0], 400)
        self.assertEqual(self.call(filename='a.pdf', size='0')[0], 400)
        self.assertEqual(self.call(filename='a.pdf', size='abc')[0], 400)
        status, body, _ = self.call(filename='a.pdf', size=str(2 * 1024 * 1024))
        self.assertEqual(status, 400)
        self.assertIn('1 MB', body['error'])

    def test_path_and_unsafe_characters_are_stripped(self):
        status, body, _ = self.call(filename='C:\\fakepath\\..\\<script>rules?.pdf')
        self.assertEqual(status, 200)
        name = body['key'][37:]
        self.assertNotIn('/', name)
        self.assertNotIn('\\', name)
        self.assertNotIn('<', name)
        self.assertTrue(name.endswith('.pdf'))

    def test_presign_error_is_not_leaked(self):
        self.api.s3_client.generate_presigned_url.side_effect = RuntimeError('AccessDenied arn:aws:secret')
        status, body, _ = self.call(filename='a.pdf')
        self.assertEqual(status, 500)
        self.assertNotIn('arn', json.dumps(body))


# ---------------------------------------------------------------------------
# Admin authorizer
# ---------------------------------------------------------------------------
TOKEN = 'a-very-long-admin-token-for-tests-123456'


class AuthorizerTests(unittest.TestCase):
    def make(self, stored=TOKEN, fail=False):
        api = load('lambdas/authorizer/lambda_function.py', 'authorizer_under_test',
                   ADMIN_TOKEN_PARAM='/neubie/test/admin-token')
        api.ssm = Mock()
        if fail:
            api.ssm.get_parameter.side_effect = RuntimeError('no access')
        else:
            api.ssm.get_parameter.return_value = {'Parameter': {'Value': stored}}
        return api

    def test_allows_correct_token_case_insensitive_header(self):
        api = self.make()
        self.assertTrue(api.lambda_handler({'headers': {'x-admin-token': TOKEN}}, None)['isAuthorized'])
        self.assertTrue(api.lambda_handler({'headers': {'X-Admin-Token': TOKEN}}, None)['isAuthorized'])
        api.ssm.get_parameter.assert_called_once_with(Name='/neubie/test/admin-token', WithDecryption=True)

    def test_denies_wrong_or_missing_token(self):
        api = self.make()
        self.assertFalse(api.lambda_handler({'headers': {'x-admin-token': TOKEN + 'x'}}, None)['isAuthorized'])
        self.assertFalse(api.lambda_handler({'headers': {}}, None)['isAuthorized'])

    def test_fails_closed_when_ssm_unreadable(self):
        api = self.make(fail=True)
        self.assertFalse(api.lambda_handler({'headers': {'x-admin-token': TOKEN}}, None)['isAuthorized'])

    def test_refuses_weak_stored_token(self):
        api = self.make(stored='short')
        self.assertFalse(api.lambda_handler({'headers': {'x-admin-token': 'short'}}, None)['isAuthorized'])


# ---------------------------------------------------------------------------
# Feedback GET / POST
# ---------------------------------------------------------------------------
class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.api = load('lambdas/feedback/lambda_function.py', 'feedback_under_test',
                        FEEDBACK_TABLE_NAME='feedback', ALLOWED_ORIGINS='https://site.example')
        self.api.table = Mock()

    def test_get_lists_newest_first_and_serialises_decimals(self):
        self.api.table.scan.return_value = {'Items': [
            {'sessionId': 's1', 'responseId': '1', 'rating': 'up', 'query': 'q1', 'answer': 'a1',
             'updatedAt': '2026-12-01T00:00:00.000Z', 'expiresAt': Decimal('1790000000')},
            {'sessionId': 's2', 'responseId': '2', 'rating': 'down', 'query': 'q2', 'answer': 'a2',
             'updatedAt': '2026-12-03T00:00:00.000Z', 'sources': ['x.pdf']},
        ]}
        r = self.api.lambda_handler({'requestContext': {'http': {'method': 'GET'}},
                                     'headers': {'origin': 'https://site.example'}}, None)
        self.assertEqual(r['statusCode'], 200)
        body = json.loads(r['body'])
        self.assertEqual([f['query'] for f in body['feedback']], ['q2', 'q1'])
        self.assertEqual(body['feedback'][0]['sources'], ['x.pdf'])
        self.assertFalse(body['truncated'])
        self.assertEqual(r['headers']['Access-Control-Allow-Origin'], 'https://site.example')

    def test_get_marks_truncated_when_more_pages(self):
        self.api.MAX_LIST_ITEMS = 1
        self.api.table.scan.return_value = {'Items': [
            {'sessionId': 's', 'responseId': str(i), 'updatedAt': str(i)} for i in range(3)],
            'LastEvaluatedKey': {'k': 1}}
        body = json.loads(self.api.lambda_handler({'requestContext': {'http': {'method': 'GET'}}}, None)['body'])
        self.assertEqual(body['count'], 1)
        self.assertTrue(body['truncated'])

    def test_post_still_saves(self):
        payload = {'sessionId': '0b1c2d3e-0000-4000-8000-000000000000', 'responseId': '1764800000000-1',
                   'rating': 'down', 'query': 'q', 'answer': 'a', 'sources': []}
        r = self.api.lambda_handler({'requestContext': {'http': {'method': 'POST'}},
                                     'body': json.dumps(payload)}, None)
        self.assertEqual(r['statusCode'], 200)
        self.api.table.update_item.assert_called_once()

    def test_unknown_origin_gets_the_configured_one(self):
        r = self.api.lambda_handler({'requestContext': {'http': {'method': 'DELETE'}},
                                     'headers': {'origin': 'https://evil.example'}}, None)
        self.assertEqual(r['statusCode'], 405)
        self.assertEqual(r['headers']['Access-Control-Allow-Origin'], 'https://site.example')


# ---------------------------------------------------------------------------
# CORS allowlist on the query, documents and admin-report Lambdas
# ---------------------------------------------------------------------------
class CorsTests(unittest.TestCase):
    QUERY_ENV = {'VECTOR_BUCKET_NAME': 'b', 'VECTOR_INDEX_NAME': 'i',
                 'GUARDRAIL_ID': 'g', 'GUARDRAIL_VERSION': '1'}

    def test_query_echoes_allowed_origin(self):
        api = load('lambdas/query/lambda_function.py', 'query_cors_under_test',
                   ALLOWED_ORIGINS='https://a.example,https://b.example', **self.QUERY_ENV)
        r = api.lambda_handler({'body': json.dumps({'query': 'hello'}),
                                'headers': {'origin': 'https://b.example'}}, None)
        self.assertEqual(r['statusCode'], 200)
        self.assertEqual(r['headers']['Access-Control-Allow-Origin'], 'https://b.example')
        r = api.lambda_handler({'body': '{', 'headers': {'origin': 'https://evil.example'}}, None)
        self.assertEqual(r['headers']['Access-Control-Allow-Origin'], 'https://a.example')

    def test_query_default_stays_open(self):
        api = load('lambdas/query/lambda_function.py', 'query_cors_default_under_test',
                   ALLOWED_ORIGINS='*', **self.QUERY_ENV)
        r = api.lambda_handler({'body': json.dumps({'query': 'thanks'})}, None)
        self.assertEqual(r['headers']['Access-Control-Allow-Origin'], '*')

    def test_documents_errors_are_generic_and_keep_cors(self):
        api = load('lambdas/documents/lambda_function.py', 'documents_under_test',
                   RAW_BUCKET_NAME='raw', VECTOR_BUCKET_NAME='vb', VECTOR_INDEX_NAME='vi',
                   ALLOWED_ORIGINS='https://admin.example')
        api.s3 = Mock()
        api.s3.get_paginator.side_effect = RuntimeError('AccessDenied arn:aws:s3:::raw')
        r = api.lambda_handler({'requestContext': {'http': {'method': 'GET'}},
                                'headers': {'origin': 'https://admin.example'}}, None)
        self.assertEqual(r['statusCode'], 500)
        self.assertNotIn('arn', r['body'])
        self.assertEqual(r['headers']['Access-Control-Allow-Origin'], 'https://admin.example')
        self.assertIn('X-Admin-Token', r['headers']['Access-Control-Allow-Headers'])


if __name__ == '__main__':
    unittest.main()
