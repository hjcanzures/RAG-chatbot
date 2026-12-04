"""Offline tests for lambdas/query: long chats where the history rewrite drifts.
No credentials or AWS calls."""
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


def load_handler():
    path = Path(__file__).resolve().parents[1] / 'lambdas' / 'query' / 'lambda_function.py'
    spec = importlib.util.spec_from_file_location('query_long_chat_under_test', path)
    module = importlib.util.module_from_spec(spec)
    env = {'VECTOR_BUCKET_NAME': 'offline-test', 'VECTOR_INDEX_NAME': 'fixture',
           'GUARDRAIL_ID': 'g', 'GUARDRAIL_VERSION': '1', 'TOP_K': '5',
           'MAX_DISTANCE': '0.6', 'RELATIVE_MARGIN': '0.12', 'MAX_PER_TABLE': '2'}
    with patch.dict(sys.modules, {'boto3': SimpleNamespace(client=Mock(return_value=Mock()))}), \
         patch.dict(os.environ, env):
        spec.loader.exec_module(module)
    return module


def hit(key, distance):
    return {'key': key, 'distance': distance,
            'metadata': {'source_text': f'text of {key}', 'source_document': f'{key}.docx'}}


# The student asks about a dean after several turns about tuition. The original
# question finds the dean chunks; the drifted rewrite finds tuition chunks that
# are much closer.
ORIGINAL = [hit('dean-nursing', 0.33), hit('dean-cas', 0.38)]
DRIFTED_REWRITE = [hit('tuition-1', 0.19), hit('tuition-2', 0.22), hit('tuition-3', 0.27)]


def body(payload):
    return {'body': io.BytesIO(json.dumps(payload).encode())}


class SelectMatchesTests(unittest.TestCase):
    def setUp(self):
        self.api = load_handler()

    def test_drifted_rewrite_cannot_push_out_original_question_chunks(self):
        keys = [m['key'] for m in self.api._select_matches([ORIGINAL, DRIFTED_REWRITE])]
        self.assertEqual(keys[0], 'dean-nursing')  # original question goes first
        self.assertIn('dean-cas', keys)
        self.assertLessEqual(len(keys), 5)

    def test_each_query_is_gated_on_its_own_best_distance(self):
        too_far = [hit('noise', 0.9)]
        keys = [m['key'] for m in self.api._select_matches([too_far, DRIFTED_REWRITE])]
        self.assertNotIn('noise', keys)
        self.assertEqual(keys, ['tuition-1', 'tuition-2', 'tuition-3'])

    def test_nothing_relevant_returns_empty(self):
        self.assertEqual(self.api._select_matches([[hit('a', 0.8)], [hit('b', 0.7)]]), [])

    def test_duplicate_chunks_are_kept_once(self):
        keys = [m['key'] for m in self.api._select_matches([ORIGINAL, ORIGINAL])]
        self.assertEqual(keys, ['dean-nursing', 'dean-cas'])


class LongChatHandlerTests(unittest.TestCase):
    def test_follow_up_is_grounded_against_rewritten_query(self):
        api = load_handler()
        rewritten = 'Where is the Office of the Registrar at New Era University?'
        api.bedrock = Mock()
        api.bedrock.apply_guardrail.return_value = {'action': 'NONE', 'assessments': []}
        api.bedrock.invoke_model.side_effect = [
            body({'content': [{'text': rewritten}]}),        # history rewrite
            body({'embeddings': [[0.1, 0.2]]}),              # embed (one of two)
            body({'embeddings': [[0.1, 0.2]]}),              # embed (two of two)
            body({'content': [{'text': 'It is on the 2nd floor.'}]}),  # answer
        ]
        api.s3vectors = Mock()
        api.s3vectors.query_vectors.return_value = {'vectors': [hit('registrar', 0.3)]}

        history = [{'role': 'user', 'content': 'How do I get my TOR?'},
                   {'role': 'assistant', 'content': 'Request it at the Office of the Registrar.'}]
        event = {'body': json.dumps({'query': 'saan yan', 'history': history})}
        result = api.lambda_handler(event, None)

        self.assertEqual(result['statusCode'], 200)
        self.assertEqual(json.loads(result['body'])['answer'], 'It is on the 2nd floor.')
        output_call = api.bedrock.apply_guardrail.call_args_list[-1]
        query_parts = [c['text']['text'] for c in output_call.kwargs['content']
                       if 'query' in c['text'].get('qualifiers', [])]
        self.assertEqual(query_parts, [rewritten])


if __name__ == '__main__':
    unittest.main()
