from collections import Counter
import unittest

from neurotext_checker.corpus import analyze_corpus
from neurotext_checker.engine import analyze_text


class CorpusTests(unittest.TestCase):
    def test_engine_parity_rates_sources_and_exact_spans(self):
        docs = [
            {'id': 'a', 'text': 'Стоит отметить, что чайник работает. В современном мире это важно.',
             'source': 'manual', 'model': 'sample-a'},
            {'id': 42, 'text': 'Стоит отметить, что миксер работает.', 'source': 'manual'},
            {'id': 'b', 'text': 'На столе лежат три книги.', 'source': 'editorial', 'kind': 'publication'},
        ]
        report = analyze_corpus(docs)
        engine_reports = [analyze_text(doc['text'], kind=doc.get('kind', 'article')) for doc in docs]
        words = sum(row.analyzed_words for row in engine_reports)
        counts = Counter(finding.id for row in engine_reports for finding in row.findings)
        findings = sum(counts.values())
        self.assertGreater(findings, 0)
        self.assertEqual(report['aggregate']['document_count'], 3)
        self.assertEqual(report['aggregate']['analyzed_words'], words)
        self.assertEqual(report['aggregate']['findings'], findings)
        self.assertEqual(report['aggregate']['findings_per_1000_words'], round(findings * 1000 / words, 3))
        self.assertFalse(report['facts_verified'])
        self.assertFalse(report['publication_assessed'])
        self.assertEqual(report['model_calls'], 0)
        self.assertEqual({row['rule_id']: row['occurrences'] for row in report['rule_frequencies']}, counts)
        self.assertEqual({row['value']: row['document_count'] for row in report['groups']['source']},
                         {'manual': 2, 'editorial': 1})
        self.assertEqual({row['value']: row['document_count'] for row in report['groups']['model']},
                         {'sample-a': 1, None: 2})
        manual_group = next(row for row in report['groups']['source'] if row['value'] == 'manual')
        manual_counts = Counter(finding.id for row in engine_reports[:2] for finding in row.findings)
        self.assertEqual({row['rule_id']: row['occurrences'] for row in manual_group['rule_frequencies']},
                         manual_counts)
        for row in manual_group['rule_frequencies']:
            self.assertEqual(row['per_1000_words'], round(row['occurrences'] * 1000 / manual_group['analyzed_words'], 3))
        sources = {doc['id']: doc['text'] for doc in docs}
        for row in report['rule_frequencies']:
            self.assertEqual(row['per_1000_words'], round(row['occurrences'] * 1000 / words, 3))
            self.assertGreaterEqual(row['affected_documents'], 1)
            for span in row['representative_spans']:
                self.assertEqual(span['fragment'], sources[span['document_id']][span['start']:span['end']])

    def test_cross_document_full_and_opener_templates_only(self):
        shared = 'Современная технология помогает быстро решать сложные задачи.'
        repeated_inside = 'Красивые фотографии показывают необычное устройство старинных часов.'
        docs = [
            {'id': 'a', 'text': f'{shared} {shared} {repeated_inside} {repeated_inside}'},
            {'id': 'b', 'text': 'Современная технология помогает быстро решать сложные задачи!'},
            {'id': 'c', 'text': 'Современная технология помогает быстро решать бытовые вопросы.'},
        ]
        report = analyze_corpus(docs)
        templates = {row['template_type']: row for row in report['repeated_templates']}
        self.assertEqual(set(templates), {'sentence', 'opener'})
        self.assertEqual(templates['sentence']['occurrences'], 3)
        self.assertEqual(templates['sentence']['affected_documents'], 2)
        self.assertEqual(templates['opener']['occurrences'], 4)
        self.assertEqual(templates['opener']['affected_documents'], 3)
        self.assertTrue(all(span['fragment'] == 'Современная технология помогает быстро решать'
                            for span in templates['opener']['representative_spans']))
        self.assertTrue(report['review_required'])
        self.assertEqual(len(report['repeated_templates']), 2)
        self.assertEqual([row['id'] for row in report['repeated_templates']],
                         [row['id'] for row in analyze_corpus(list(reversed(docs)))['repeated_templates']])
        source_texts = {doc['id']: doc['text'] for doc in docs}
        for row in report['repeated_templates']:
            self.assertEqual(len(row['representative_spans']), row['affected_documents'])
            for span in row['representative_spans']:
                self.assertEqual(span['fragment'], source_texts[span['document_id']][span['start']:span['end']])

    def test_additional_cases_and_unknown_values(self):
        report = analyze_corpus([{'id': 'zero', 'text': '...'}])
        self.assertEqual(report['aggregate']['analyzed_words'], 0)
        self.assertIsNone(report['aggregate']['findings_per_1000_words'])
        self.assertIsNone(report['groups']['source'][0]['value'])

    def test_validation_precedes_analysis(self):
        invalid = [None, [], 'x', [None], [{'id': True, 'text': 'x'}],
                   [{'id': 'a', 'text': ' ' }], [{'id': 'a', 'text': 'x' * 20001}],
                   [{'id': 'a', 'text': 'x', 'source': 100}],
                   [{'id': 'a', 'text': 'x', 'model': []}],
                   [{'id': 'a', 'text': 'x', 'kind': 'bad'}],
                   [{'id': 'duplicate', 'text': 'x'}, {'id': 'duplicate', 'text': 'y'}],
                   [{'id': n, 'text': 'x'} for n in range(101)],
                   [{'id': n, 'text': 'x' * 20000} for n in range(16)]]
        for index, documents in enumerate(invalid):
            with self.subTest(index=index), self.assertRaises(ValueError):
                analyze_corpus(documents)


if __name__ == '__main__':
    unittest.main()
