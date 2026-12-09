"""Offline tests: fallback replies never show the model's own framing.
Run: python3 -m pytest -q tests/test_query_fallback_cleanup.py"""
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

PATH = Path(__file__).resolve().parents[1] / 'lambdas' / 'query' / 'lambda_function.py'


def load():
    spec = importlib.util.spec_from_file_location('query_fallback_under_test', PATH)
    module = importlib.util.module_from_spec(spec)
    env = {'VECTOR_BUCKET_NAME': 'b', 'VECTOR_INDEX_NAME': 'i', 'GUARDRAIL_ID': 'g', 'GUARDRAIL_VERSION': '1'}
    with patch.dict(sys.modules, {'boto3': SimpleNamespace(client=Mock(return_value=Mock()))}), \
         patch.dict(os.environ, env):
        spec.loader.exec_module(module)
    return module


class CleanFallbackTests(unittest.TestCase):
    def setUp(self):
        self.api = load()

    def test_preamble_and_separators_are_removed(self):
        # Seen live on Dec 4 for "What antibiotics should I take for my cough?"
        raw = ("Here's a natural fallback response for that situation:\n\n---\n\n"
               "That's outside what I can help with. A doctor or pharmacist can advise you.\n\n---")
        self.assertEqual(self.api._clean_fallback(raw),
                         "That's outside what I can help with. A doctor or pharmacist can advise you.")

    def test_preamble_without_separator(self):
        raw = "Sure, here is a short reply:\nI can't help with that, but I can answer NEU questions."
        self.assertEqual(self.api._clean_fallback(raw), "I can't help with that, but I can answer NEU questions.")

    def test_wrapping_quotes_are_removed(self):
        self.assertEqual(self.api._clean_fallback('"I can\'t help with that."'), "I can't help with that.")

    def test_normal_reply_is_unchanged(self):
        for text in ["That's outside what I can help with.",
                     "Hindi ko masasagot iyan, pero matutulungan kita sa NEU.",
                     "Line one.\n\n- bullet a\n- bullet b"]:
            self.assertEqual(self.api._clean_fallback(text), text)

    def test_natural_fallback_returns_cleaned_text(self):
        self.api.bedrock = Mock()
        self.api.bedrock.invoke_model.return_value = {'body': io.BytesIO(json.dumps({'content': [{'text':
            "Here's a natural fallback response:\n---\nI can only help with NEU questions."}]}).encode())}
        with patch('sys.stdout', new=io.StringIO()):
            out = self.api._natural_fallback({'topicPolicy'}, 'Advice')
        self.assertEqual(out, "I can only help with NEU questions.")

    def test_empty_model_reply_uses_static_message(self):
        self.api.bedrock = Mock()
        self.api.bedrock.invoke_model.return_value = {'body': io.BytesIO(json.dumps({'content': [{'text': "---"}]}).encode())}
        with patch('sys.stdout', new=io.StringIO()):
            out = self.api._natural_fallback({'topicPolicy'}, 'Advice')
        self.assertEqual(out, self.api.FRIENDLY_MESSAGES['topicPolicy'])


if __name__ == '__main__':
    unittest.main()
