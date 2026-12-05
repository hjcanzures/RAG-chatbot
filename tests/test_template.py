"""Checks that template.yaml matches the Lambda code it deploys.
Run: python3 -m pytest -q tests/test_template.py (cfn-lint runs when installed)."""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = (ROOT / 'template.yaml').read_text(encoding='utf-8')


def required_env(rel):
    """Environment variables a Lambda reads with os.environ[...] (no default)."""
    return set(re.findall(r'os\.environ\["([A-Z_]+)"\]', (ROOT / rel).read_text(encoding='utf-8')))


def function_block(name):
    start = TEMPLATE.index(f'\n  {name}:\n')
    nxt = re.search(r'\n  [A-Z][A-Za-z0-9]+:\n', TEMPLATE[start + 1:])
    return TEMPLATE[start: start + 1 + nxt.start()] if nxt else TEMPLATE[start:]


FUNCTIONS = {
    'QueryFunction': 'lambdas/query/lambda_function.py',
    'IngestionFunction': 'lambdas/ingestion/lambda_function.py',
    'UploadUrlFunction': 'lambdas/upload/lambda_function.py',
    'DocumentsFunction': 'lambdas/documents/lambda_function.py',
    'FeedbackFunction': 'lambdas/feedback/lambda_function.py',
    'AdminReportsFunction': 'lambdas/admin_reports/lambda_function.py',
    'AuthorizerFunction': 'lambdas/authorizer/lambda_function.py',
}


class TemplateTests(unittest.TestCase):
    def test_every_required_env_var_is_set(self):
        for logical_id, rel in FUNCTIONS.items():
            block = function_block(logical_id)
            self.assertIn(f'CodeUri: {Path(rel).parent.as_posix()}/', block, logical_id)
            for var in required_env(rel):
                self.assertRegex(block, rf'\n\s+{var}:', f'{logical_id} is missing {var}')

    def test_admin_routes_use_the_authorizer(self):
        for path, method in [('/upload-url', 'GET'), ('/documents', 'GET'), ('/documents', 'DELETE'),
                             ('/feedback', 'GET'), ('/admin/failed-ingestions', 'GET'),
                             ('/admin/unanswered-questions', 'GET'), ('/admin/audit-logs', 'GET')]:
            line = re.search(rf'Method: {method}, Path: {re.escape(path)}(,[^}}]*)? }}', TEMPLATE)
            self.assertIsNotNone(line, f'{method} {path} route missing')
            self.assertIn('AdminTokenAuthorizer', line.group(0), f'{method} {path} is not protected')

    def test_public_routes_are_throttled(self):
        for route in ('"POST /query"', '"POST /feedback"'):
            self.assertIn(route, TEMPLATE)

    @unittest.skipUnless(shutil.which('cfn-lint'), 'cfn-lint not installed')
    def test_cfn_lint(self):
        result = subprocess.run(['cfn-lint', str(ROOT / 'template.yaml')], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
