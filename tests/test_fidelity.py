import unittest

from neurotext_checker.fidelity import compare_revisions


class FidelityTests(unittest.TestCase):
    def assert_exact_spans(self, original, revised, records):
        for record in records:
            for name, text in (("original_spans", original), ("revised_spans", revised)):
                for span in record[name]:
                    self.assertEqual(span["fragment"], text[span["start"]:span["end"]])

    def test_identical_revision_and_exact_terms(self):
        text = 'Комплект AB-123 весит 10 кг. Он называется «Север». https://example.com/a'
        report = compare_revisions(text, text, protected_phrases=['AB-123', 'Север'],
                                   required_claims=['Комплект AB-123 весит 10 кг.'])
        self.assertFalse(report['review_required'])
        self.assertFalse(report['facts_verified'])
        self.assertFalse(report['semantic_equivalence_assessed'])
        self.assertEqual(report['model_calls'], 0)
        self.assertFalse(report['literal_changes'])
        self.assertFalse(report['claim_changes'])
        self.assertTrue(all(row['status'] == 'preserved' for row in report['protected_phrases']))
        self.assert_exact_spans(text, text, report['protected_phrases'] + report['required_claims'])

    def test_literal_and_polarity_changes_have_exact_evidence(self):
        original = '🎁 Товар AB-123 весит 10 кг и не содержит добавок. Название «Север». https://example.com/a'
        revised = '🎁 Товар AB-124 весит 12 г и содержит добавки. Название «Юг». https://example.com/b'
        report = compare_revisions(original, revised, protected_phrases=['AB-123'],
                                   required_claims=['не содержит добавок', 'доставка бесплатна'])
        statuses = [row['status'] for row in report['required_claims']]
        self.assertEqual(statuses, ['missing_from_revised', 'missing_from_original'])
        categories = {row['category'] for row in report['literal_changes']}
        self.assertEqual(categories, {'number', 'quantity', 'url', 'quote', 'identifier', 'polarity'})
        self.assertEqual(report['protected_phrases'][0]['status'], 'missing_from_revised')
        self.assertTrue(report['review_required'])
        self.assert_exact_spans(original, revised, report['literal_changes'] + report['claim_changes'])

    def test_sentence_rewrite_is_candidate_and_disjoint_claims_survive(self):
        original = 'Товар содержит 10 кг хлопка. Доставка бесплатная.'
        revised = 'Товар не содержит 12 кг хлопка. Размер регулируется.'
        report = compare_revisions(original, revised)
        rows = {row['change']: row for row in report['claim_changes']}
        self.assertEqual(set(rows), {'rewritten', 'removed', 'added'})
        self.assertTrue(rows['rewritten']['polarity_changed'])
        self.assertFalse(rows['rewritten']['meaning_assessed'])
        self.assertIn('не', rows['rewritten']['revised_polarity'])
        self.assert_exact_spans(original, revised, report['claim_changes'])

    def test_moved_exact_sentences_and_overlapping_phrase_counts(self):
        report = compare_revisions('Запись ААА. Второй пример.', 'Второй пример. Запись ААА.',
                                   protected_phrases=['АА'])
        self.assertEqual(report['claim_changes'], [])
        self.assertTrue(report['review_required'])
        self.assertEqual(report['protected_phrases'][0]['original_count'], 2)
        self.assertEqual(report['protected_phrases'][0]['status'], 'preserved')

    def test_exact_metadata_evidence_is_bounded_and_counts_are_complete(self):
        report = compare_revisions('а' * 1000, 'а' * 900, protected_phrases=['аа'])
        row = report['protected_phrases'][0]
        self.assertEqual(row['status'], 'count_changed')
        self.assertEqual((row['original_count'], row['revised_count']), (999, 899))
        self.assertTrue(row['evidence_truncated'])
        self.assertEqual(len(row['original_spans']), 50)

    def test_signed_english_values_and_negation(self):
        report = compare_revisions('It is not rated for -10 kg.', 'It is rated for +10 kg.')
        evidence = {(row['category'], row['value']) for row in report['literal_changes']}
        self.assertTrue({('number', '-10'), ('number', '+10'), ('quantity', '-10 kg'),
                         ('quantity', '+10 kg'), ('polarity', 'not')} <= evidence)

    def test_validation(self):
        for original, revised, kwargs in [(None, '', {}), ('x' * 20001, '', {}),
                                          ('x', 'y', {'protected_phrases': 'x'}),
                                          ('x', 'y', {'required_claims': [' ']}),
                                          ('x', 'y', {'protected_phrases': ['x'] * 201})]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                compare_revisions(original, revised, **kwargs)


if __name__ == '__main__':
    unittest.main()
