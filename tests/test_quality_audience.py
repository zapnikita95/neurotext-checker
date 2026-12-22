import unittest

from neurotext_checker.quality_audience import check_audience


class AudienceQualityTests(unittest.TestCase):
    def test_customer_brief_and_first_use_term(self):
        text = 'API доступен в кабинете. Клиент получает отчёт за 10 минут.'
        report = check_audience(text, audience='customer', goal='Отправьте заявку',
                                expected_takeaways=['отчёт за 10 минут', 'уведомление по почте'])
        self.assertEqual(report['audience']['profile'], 'customer')
        self.assertEqual(report['status'], 'needs_review')
        self.assertFalse(report['human_comprehension_verified'])
        self.assertFalse(report['publication_assessed'])
        self.assertFalse(report['facts_verified'])
        self.assertEqual(report['model_calls'], 0)
        expectations = {item['expected']: item for item in report['expectations']}
        self.assertEqual(expectations['отчёт за 10 минут']['status'], 'exact_evidence')
        self.assertEqual(expectations['уведомление по почте']['status'], 'not_located')
        self.assertEqual(expectations['Отправьте заявку']['status'], 'not_located')
        gap = next(item for item in report['gaps'] if item['id'] == 'audience.unexplained_term')
        self.assertEqual(text[gap['start']:gap['end']], 'API')
        evidence = expectations['отчёт за 10 минут']['evidence']
        self.assertEqual(text[evidence['start']:evidence['end']], 'отчёт за 10 минут')

    def test_explicit_definition_and_specialist_differ(self):
        defined = check_audience('API (интерфейс программирования приложений) возвращает отчёт.', audience='newcomer')
        self.assertNotIn('audience.unexplained_term', {item['id'] for item in defined['gaps']})
        specialist = check_audience('API возвращает отчёт.', audience='specialist')
        self.assertNotIn('audience.unexplained_term', {item['id'] for item in specialist['gaps']})
        glossary = check_audience('API возвращает отчёт.', audience='specialist', glossary={'API': 'интерфейс приложений'})
        self.assertIn('интерфейс приложений', glossary['gaps'][0]['suggestion'])

    def test_lexical_overlap_does_not_claim_understanding(self):
        result = check_audience('Клиент получает итоговый отчёт.', audience='customer',
                                expected_takeaways=['Клиент получает отчёт о продажах'])
        self.assertEqual(result['expectations'][0]['status'], 'candidate_evidence')
        self.assertTrue(result['review_required'])
        self.assertFalse(result['human_comprehension_verified'])

    def test_negative_claim_is_not_counted_as_exact_positive_evidence(self):
        report = check_audience('Клиент не получает отчёт за 10 минут.', audience='customer',
                                expected_takeaways=['получает отчёт за 10 минут'])
        self.assertEqual(report['expectations'][0]['status'], 'potential_conflict')
        self.assertIn('не получает', report['expectations'][0]['evidence']['fragment'])

    def test_existing_landing_and_narrative_routes_reused(self):
        report = check_audience('# Банка растёт\n\nЗвёзды падают в банку.', kind='presentation')
        self.assertEqual(report['stranger_briefing']['verdict'], 'нет')
        self.assertIn('briefing.opaque-heading', {item['id'] for item in report['gaps']})
        narrative = check_audience('Он возвращается домой.\n\nНо дослушай до Марины.', audience='reader')
        self.assertIn('audience.unanchored-pronoun', {item['id'] for item in narrative['gaps']})

    def test_validation(self):
        for args in ({'text': ''}, {'text': 'Текст.', 'audience': ''},
                     {'text': 'Текст.', 'expected_takeaways': 'word'},
                     {'text': 'Текст.', 'glossary': {'API': 7}}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                check_audience(**args)


if __name__ == '__main__':
    unittest.main()
