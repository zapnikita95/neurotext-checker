import json
import secrets
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from starlette.testclient import TestClient
from neurotext_checker.cloud import create_app
from neurotext_checker.local_mcp import check_audience_quality, compare_text_revisions, analyze_text_corpus

ROOT = Path(__file__).resolve().parents[1]
TOKEN = secrets.token_urlsafe(32)
HEADERS = {'Authorization': 'Bearer ' + TOKEN}


class QualityIntegrationTests(unittest.TestCase):
    def test_authenticated_rest_and_validation(self):
        with tempfile.TemporaryDirectory() as temporary, TestClient(create_app(TOKEN, batch_db_path=Path(temporary)/'queue.sqlite3')) as client:
            request = {'text': 'Клиент получает отчёт.', 'audience': 'customer', 'expected_takeaways': ['отчёт']}
            self.assertEqual(client.post('/api/quality/audience', json=request).status_code, 401)
            result = client.post('/api/quality/audience', json=request, headers=HEADERS)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()['expectations'][0]['status'], 'exact_evidence')
            case = {'text': 'Команда выявила проблему, разработала решение и проверила результат.', 'kind': 'case_study'}
            editorial = client.post('/api/analyze', json=case, headers=HEADERS)
            self.assertEqual(editorial.status_code, 200)
            self.assertEqual(editorial.json()['kind'], 'case_study')
            self.assertEqual(len(editorial.json()['editorial_review']['criteria']), 10)
            audience = client.post('/api/quality/audience', json=case, headers=HEADERS)
            self.assertEqual(audience.status_code, 200)
            self.assertEqual(len(audience.json()['editorial_review']['case_profile']), 5)
            compare = client.post('/api/quality/compare', json={'original': 'Цена 100 ₽.', 'revised': 'Цена 200 ₽.'}, headers=HEADERS)
            self.assertEqual(compare.status_code, 200)
            self.assertTrue(compare.json()['literal_changes'])
            corpus = client.post('/api/quality/corpus', json={'documents': [{'id': 'a', 'text': 'Стоит отметить, что это решение.'}, {'id': 'b', 'text': 'Стоит отметить, что это решение.'}]}, headers=HEADERS)
            self.assertEqual(corpus.status_code, 200)
            self.assertEqual(corpus.json()['aggregate']['document_count'], 2)
            self.assertEqual(client.post('/api/quality/invalid', json={}, headers=HEADERS).status_code, 400)
            self.assertEqual(client.post('/api/quality/corpus', json={'documents': [], 'allow_external': True}, headers=HEADERS).status_code, 400)

    def test_local_mcp_tools_and_cli(self):
        self.assertEqual(check_audience_quality('Клиент получает отчёт.', audience='customer')['kind'], 'audience_quality')
        self.assertTrue(compare_text_revisions('Цена 100 ₽.', 'Цена 200 ₽.')['review_required'])
        self.assertEqual(analyze_text_corpus([{'id': 'a', 'text': 'Текст.'}])['aggregate']['document_count'], 1)
        result = subprocess.run([sys.executable, '-m', 'neurotext_checker', '--quality', 'compare'],
                                input=json.dumps({'original': 'Цена 100 ₽.', 'revised': 'Цена 200 ₽.'}),
                                cwd=ROOT, capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['literal_changes'])


if __name__ == '__main__': unittest.main()
