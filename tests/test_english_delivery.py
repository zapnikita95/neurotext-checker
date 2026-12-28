import json
import secrets
import tempfile
import unittest
from pathlib import Path

from starlette.testclient import TestClient
from neurotext_checker.cloud import create_app
from neurotext_checker.local_mcp import check_delivery_quality
from neurotext_checker.quality import run_quality
from neurotext_checker.quality_audience import check_audience


class EnglishDeliveryTests(unittest.TestCase):
    def test_employer_and_missing_information(self):
        text = 'I designed and implemented an MCP service. It processed 500 files.'
        result = check_audience(text, audience='employer', goal='Explain my role',
                                expected_takeaways=['processed 500 files', 'saved 10 hours'])
        self.assertEqual(result['language'], 'en')
        self.assertTrue(all(row['status'] == 'candidate_evidence' for row in result['checks']))
        self.assertEqual([row['status'] for row in result['expectations']],
                         ['not_located', 'exact_evidence', 'not_located'])
        gap = next(item for item in result['gaps'] if item['fragment'] == 'MCP')
        self.assertEqual(text[gap['start']:gap['end']], 'MCP')
        self.assertFalse(result['human_comprehension_verified'])

    def test_acronym_and_negation(self):
        result = check_audience('MCP stands for Model Context Protocol. The tool does not save files.',
                                expected_takeaways=['save files'], glossary={'MCP': 'Model Context Protocol'})
        self.assertFalse(any(row['fragment'] == 'MCP' for row in result['gaps']))
        self.assertEqual(result['expectations'][0]['status'], 'potential_conflict')

    def test_combined_requires_real_brief_and_preserves_offsets(self):
        text = "In today's fast-paced world, I built a tool. It checked 500 files."
        result = check_delivery_quality('employer', 'I built a tool', ['checked 500 files'], text=text,
                                        kind='presentation')
        self.assertEqual(result['language'], 'en')
        self.assertEqual(result['status'], 'needs_review')
        self.assertTrue(any(row['id'] == 'en.empty-intro' for row in result['style']['findings']))
        self.assertEqual(result['audience']['expectations'][1]['status'], 'exact_evidence')
        self.assertFalse(result['publication_assessed'])
        self.assertEqual(result['model_calls'], 0)
        with self.assertRaises(ValueError):
            check_delivery_quality('employer', '', [], text=text)
        with self.assertRaises(ValueError):
            check_delivery_quality('employer', 'review', ['role'], text=text, document={})

    def test_structured_and_hosted_route(self):
        request = {'document': {'blocks': [{'id': 'headline', 'role': 'title', 'text': 'Report'},
                                          {'id': 'body', 'role': 'body', 'text': 'I tested 10 files.'}]},
                   'audience': 'employer', 'goal': 'I tested 10 files', 'expected_takeaways': ['10 files'], 'language': 'en'}
        local = run_quality('delivery', request)
        token = secrets.token_urlsafe(32)
        with tempfile.TemporaryDirectory() as directory, TestClient(create_app(token, batch_db_path=Path(directory)/'queue.db')) as client:
            headers = {'Authorization': 'Bearer ' + token}
            self.assertEqual(client.post('/api/quality/delivery', json=request).status_code, 401)
            response = client.post('/api/quality/delivery', json=request, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), local)
            rules = client.get('/api/rules?language=en', headers=headers).json()
            self.assertTrue(any(rule['id'].startswith('en.') for rule in rules['builtin']))
            self.assertEqual(client.post('/api/quality/delivery', json={'text':'A tool'}, headers=headers).status_code, 400)

    def test_mixed_corpus_uses_correct_catalog(self):
        report = run_quality('corpus', {'documents': [
            {'id': 'en', 'text': "In today's fast-paced world, we built a tool."},
            {'id': 'ru', 'text': 'Стоит отметить, что мы сделали инструмент.'},
        ]})
        by_id = {row['id']: row for row in report['documents']}
        self.assertEqual(by_id['en']['language'], 'en')
        self.assertEqual(by_id['ru']['language'], 'ru')
        self.assertIn('en.empty-intro', by_id['en']['rule_counts'])
        self.assertTrue(by_id['ru']['rule_counts'])
        self.assertEqual(len(report['groups']['language']), 2)


if __name__ == '__main__':
    unittest.main()
