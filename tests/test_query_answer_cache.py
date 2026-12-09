"""Offline tests for the answer cache in lambdas/query. No credentials or AWS calls.
Run: python3 tests/test_query_answer_cache.py"""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

PATH = Path(__file__).resolve().parents[1] / 'lambdas' / 'query' / 'lambda_function.py'


def load_handler(**extra_env):
    spec = importlib.util.spec_from_file_location('query_cache_under_test', PATH)
    module = importlib.util.module_from_spec(spec)
    env = {'VECTOR_BUCKET_NAME': 'offline-test', 'VECTOR_INDEX_NAME': 'fixture',
           'GUARDRAIL_ID': 'g', 'GUARDRAIL_VERSION': '1', 'CACHE_INDEX_NAME': 'answer-cache'}
    env.update(extra_env)
    with patch.dict(sys.modules, {'boto3': SimpleNamespace(client=Mock(return_value=Mock()))}), \
         patch.dict(os.environ, env):
        spec.loader.exec_module(module)
    return module


def hit(key, distance, text=None):
    return {'key': key, 'distance': distance,
            'metadata': {'source_text': text or f'text of {key}', 'source_document': f'{key}.docx'}}


def body(payload):
    return {'body': io.BytesIO(json.dumps(payload).encode())}


def script_fingerprint(matches, n):
    """Copy of fingerprint() in evaluation/cache_threshold_test.py."""
    parts = [f"{m['key']}:{hashlib.sha256(m['metadata']['source_text'].encode()).hexdigest()[:12]}"
             for m in matches[:n]]
    return hashlib.sha256("|".join(sorted(parts)).encode()).hexdigest()


CHUNKS = [hit('tuition-bsit', 0.20), hit('fees-table', 0.24)]
NO_GUARDRAIL = {'action': 'NONE', 'assessments': []}


def make_api(cache_entries, chunks=CHUNKS, answer='BSIT tuition is PHP 30,000 per semester.', **env):
    """Handler with mocked AWS. cache_entries is what the cache index returns."""
    api = load_handler(**env)
    api.bedrock = Mock()
    api.bedrock.apply_guardrail.return_value = NO_GUARDRAIL
    api.bedrock.invoke_model.side_effect = lambda **kw: (
        body({'embeddings': [[0.1, 0.2]]}) if kw['modelId'] == api.EMBED_MODEL_ID
        else body({'content': [{'text': answer}]}))
    api.s3vectors = Mock()

    def query_vectors(**kw):
        return {'vectors': cache_entries if kw['indexName'] == 'answer-cache' else chunks}
    api.s3vectors.query_vectors.side_effect = query_vectors
    return api


def entry(api, distance, answer='Cached answer.', fingerprint=None, age=0, rules_version=None):
    return {'key': 'x', 'distance': distance, 'metadata': {
        'answer': answer, 'created_at': int(time.time() - age),
        'fingerprint': fingerprint or api._chunk_fingerprint(CHUNKS),
        'rules_version': rules_version or api.ANSWER_RULES_VERSION}}


def ask(api, query='How much is the tuition for BSIT per semester?', history=None):
    event = {'body': json.dumps({'query': query, 'history': history or []})}
    result = api.lambda_handler(event, None)
    return json.loads(result['body'])


def chat_calls(api):
    return [c for c in api.bedrock.invoke_model.call_args_list
            if c.kwargs['modelId'] == api.CHAT_MODEL_ID]


class FingerprintTests(unittest.TestCase):
    def test_same_recipe_as_threshold_test(self):
        api = load_handler()
        for n in (1, 2, 3):
            self.assertEqual(api._chunk_fingerprint(CHUNKS, n), script_fingerprint(CHUNKS, n))

    def test_edited_chunk_text_changes_fingerprint(self):
        api = load_handler()
        edited = [hit('tuition-bsit', 0.20, 'new fee'), CHUNKS[1]]
        self.assertNotEqual(api._chunk_fingerprint(CHUNKS), api._chunk_fingerprint(edited))

    def test_default_threshold_is_the_tested_safe_value(self):
        self.assertEqual(load_handler().CACHE_MAX_DISTANCE, 0.05)

    def test_cache_key_ignores_case_and_punctuation(self):
        api = load_handler()
        self.assertEqual(api._cache_key('Where do I pay my tuition?'),
                         api._cache_key('  where do i pay my TUITION '))


class CacheHitTests(unittest.TestCase):
    def test_close_question_same_chunks_is_served_from_cache(self):
        api = make_api([])
        api.s3vectors.query_vectors.side_effect = None
        api.s3vectors.query_vectors.side_effect = lambda **kw: {
            'vectors': [entry(api, 0.03)] if kw['indexName'] == 'answer-cache' else CHUNKS}
        out = ask(api)
        self.assertEqual(out, {'answer': 'Cached answer.', 'cached': True})
        self.assertEqual(chat_calls(api), [])  # no Claude call
        # only the input guardrail ran
        self.assertEqual(api.bedrock.apply_guardrail.call_count, 1)
        api.s3vectors.put_vectors.assert_not_called()

    def test_embedding_is_computed_once_and_reused(self):
        api = make_api([])
        ask(api)
        embeds = [c for c in api.bedrock.invoke_model.call_args_list
                  if c.kwargs['modelId'] == api.EMBED_MODEL_ID]
        self.assertEqual(len(embeds), 1)


class CacheMissTests(unittest.TestCase):
    def assert_miss(self, api):
        out = ask(api)
        self.assertNotIn('cached', out)
        self.assertEqual(len(chat_calls(api)), 1)
        return out

    def test_too_far_is_a_miss(self):
        api = make_api([])
        api.s3vectors.query_vectors.side_effect = lambda **kw: {
            'vectors': [entry(api, 0.081)] if kw['indexName'] == 'answer-cache' else CHUNKS}
        self.assert_miss(api)

    def test_different_chunks_is_a_miss(self):
        api = make_api([])
        api.s3vectors.query_vectors.side_effect = lambda **kw: {
            'vectors': [entry(api, 0.01, fingerprint='other')] if kw['indexName'] == 'answer-cache' else CHUNKS}
        self.assert_miss(api)

    def test_expired_entry_is_a_miss(self):
        api = make_api([])
        api.s3vectors.query_vectors.side_effect = lambda **kw: {
            'vectors': [entry(api, 0.01, age=8 * 86400)] if kw['indexName'] == 'answer-cache' else CHUNKS}
        self.assert_miss(api)

    def test_cache_error_falls_back_to_normal_answer(self):
        api = make_api([])

        def query_vectors(**kw):
            if kw['indexName'] == 'answer-cache':
                raise RuntimeError('index missing')
            return {'vectors': CHUNKS}
        api.s3vectors.query_vectors.side_effect = query_vectors
        api.s3vectors.put_vectors.side_effect = RuntimeError('index missing')
        out = self.assert_miss(api)
        self.assertEqual(out['answer'], 'BSIT tuition is PHP 30,000 per semester.')


class SampleDataTests(unittest.TestCase):
    def test_answer_from_older_rules_is_not_served(self):
        api = make_api([])
        api.s3vectors.query_vectors.side_effect = lambda **kw: {
            'vectors': [entry(api, 0.03, rules_version='old')] if kw['indexName'] == 'answer-cache' else CHUNKS}
        out = ask(api)
        self.assertNotIn('cached', out)
        self.assertEqual(len(chat_calls(api)), 1)

    def test_entry_without_rules_version_is_not_served(self):
        api = make_api([])
        old = entry(api, 0.03)
        del old['metadata']['rules_version']
        api.s3vectors.query_vectors.side_effect = lambda **kw: {
            'vectors': [old] if kw['indexName'] == 'answer-cache' else CHUNKS}
        self.assertNotIn('cached', ask(api))

    def _context_sent(self, chunks, **env):
        api = make_api([], chunks=chunks, **env)
        ask(api)
        call = chat_calls(api)[0]
        return json.loads(call.kwargs['body'])['messages'][-1]['content']

    def test_mock_document_passages_are_labelled(self):
        chunks = [hit('dean', 0.2, 'Dean: Dr. A'), hit('courses', 0.22, 'BS Nursing is offered')]
        chunks[0]['metadata']['source_document'] = 'abc-NEU_Mock_Deans_and_Academic_Heads.docx'
        chunks[1]['metadata']['source_document'] = 'abc-NEU_Courses_and_Academic_Programs.docx'
        context = self._context_sent(chunks)
        self.assertIn('[SAMPLE DATA] Dean: Dr. A', context)
        self.assertNotIn('[SAMPLE DATA] BS Nursing', context)
        self.assertIn('BS Nursing is offered', context)

    def test_label_can_be_turned_off(self):
        chunks = [hit('dean', 0.2, 'Dean: Dr. A')]
        chunks[0]['metadata']['source_document'] = 'MOCK_policy.pdf'
        self.assertNotIn('[SAMPLE DATA]', self._context_sent(chunks, SAMPLE_DATA_PATTERN=''))

    def test_grounding_check_uses_plain_text(self):
        chunks = [hit('dean', 0.2, 'Dean: Dr. A')]
        chunks[0]['metadata']['source_document'] = 'MOCK_policy.pdf'
        api = make_api([], chunks=chunks)
        ask(api)
        out_call = api.bedrock.apply_guardrail.call_args_list[-1].kwargs
        self.assertEqual(out_call['content'][0]['text']['text'], 'Dean: Dr. A')

    def test_system_prompt_explains_the_label(self):
        api = make_api([])
        self.assertIn('[SAMPLE DATA]', api.SYSTEM_PROMPT)


class CacheStoreTests(unittest.TestCase):
    def test_clean_answer_is_stored(self):
        api = make_api([])
        ask(api)
        api.s3vectors.put_vectors.assert_called_once()
        v = api.s3vectors.put_vectors.call_args.kwargs['vectors'][0]
        self.assertEqual(api.s3vectors.put_vectors.call_args.kwargs['indexName'], 'answer-cache')
        self.assertEqual(v['metadata']['answer'], 'BSIT tuition is PHP 30,000 per semester.')
        self.assertEqual(v['metadata']['fingerprint'], api._chunk_fingerprint(CHUNKS))
        self.assertEqual(v['metadata']['rules_version'], api.ANSWER_RULES_VERSION)
        self.assertEqual(v['data'], {'float32': [0.1, 0.2]})
        self.assertNotIn('question', v['metadata'])  # student text is not stored

    def test_clarifying_question_is_not_stored(self):
        api = make_api([], answer='Which program are you enrolling in?')
        ask(api)
        api.s3vectors.put_vectors.assert_not_called()

    def test_blocked_output_is_not_stored(self):
        api = make_api([])
        api.bedrock.apply_guardrail.side_effect = [NO_GUARDRAIL, {
            'action': 'GUARDRAIL_INTERVENED', 'outputs': [{'text': 'x'}],
            'assessments': [{'contextualGroundingPolicy': {'filters': [{'action': 'BLOCKED'}]}}]}]
        ask(api)
        api.s3vectors.put_vectors.assert_not_called()

    def test_masked_input_skips_cache(self):
        api = make_api([])
        api.bedrock.apply_guardrail.side_effect = [
            {'action': 'GUARDRAIL_INTERVENED', 'outputs': [{'text': 'my number is {PHONE}'}],
             'assessments': [{'sensitiveInformationPolicy': {'piiEntities': [{'action': 'ANONYMIZED'}]}}]},
            NO_GUARDRAIL]
        ask(api, query='my number is 09171234567, how much is BSIT tuition')
        cache_queries = [c for c in api.s3vectors.query_vectors.call_args_list
                         if c.kwargs['indexName'] == 'answer-cache']
        self.assertEqual(cache_queries, [])
        api.s3vectors.put_vectors.assert_not_called()

    def test_follow_up_with_history_skips_cache(self):
        api = make_api([])
        history = [{'role': 'user', 'content': 'How do I get my TOR?'},
                   {'role': 'assistant', 'content': 'At the Office of the Registrar.'}]
        ask(api, query='saan yan', history=history)
        cache_queries = [c for c in api.s3vectors.query_vectors.call_args_list
                         if c.kwargs['indexName'] == 'answer-cache']
        self.assertEqual(cache_queries, [])
        api.s3vectors.put_vectors.assert_not_called()

    def test_disabled_without_index_name(self):
        api = make_api([], CACHE_INDEX_NAME='')
        ask(api)
        indexes = {c.kwargs['indexName'] for c in api.s3vectors.query_vectors.call_args_list}
        self.assertEqual(indexes, {'fixture'})
        api.s3vectors.put_vectors.assert_not_called()

    def test_cache_enabled_zero_turns_it_off(self):
        api = make_api([], CACHE_ENABLED='0')
        ask(api)
        api.s3vectors.put_vectors.assert_not_called()


if __name__ == '__main__':
    unittest.main()
