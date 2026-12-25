import json
import subprocess
import sys
import unittest
from pathlib import Path

from neurotext_checker.editorial_review import review_editorial
from neurotext_checker.engine import analyze_text, get_rule_sets
from neurotext_checker.quality_audience import check_audience
from neurotext_checker.local_mcp import analyze_text as mcp_analyze, check_audience_quality


class EditorialReviewTests(unittest.TestCase):
    def criteria(self, report):
        return {row['id']: row for row in report['criteria']}

    def assert_exact_spans(self, text, report):
        for row in [*report['criteria'], *(report['case_profile'] or [])]:
            for span in [*row.get('evidence', []), *row.get('issues', [])]:
                self.assertEqual(span['fragment'], text[span['start']:span['end']])
                self.assertLess(span['start'], span['end'])

    def test_general_criteria_not_only_professional_cases(self):
        text = 'Он вернулся домой. В письме описали Марину.\n\n## Глава\n#### Конец'
        review = review_editorial(text, kind='publication')
        criteria = self.criteria(review)
        self.assertEqual(len(criteria), 10)
        self.assertTrue(criteria['editorial.knowledge_order']['issues'])
        self.assertTrue(criteria['editorial.entity_context']['issues'])
        self.assertTrue(criteria['editorial.form']['issues'])
        self.assertIsNone(review['case_profile'])
        self.assertFalse(review['facts_verified'])
        self.assertFalse(review['human_comprehension_verified'])
        self.assertEqual(review['model_calls'], 0)
        self.assert_exact_spans(text, review)

    def test_case_profile_english_and_boundaries(self):
        text = 'At Northwind, a retail company, shoppers could not find products because the catalog omitted colors. I built a tool and our team reviewed its results. Conversion rose from 12% to 14% after deployment. Source: https://example.com/case'
        review = review_editorial(text, kind='case_study')
        checks = self.criteria(review)
        self.assertTrue(checks['editorial.entity_context']['evidence'])
        self.assertTrue(checks['editorial.significance']['evidence'])
        self.assertTrue(checks['editorial.rationale']['evidence'])
        self.assertTrue(checks['editorial.agency']['evidence'])
        self.assertTrue(checks['editorial.scope']['evidence'])
        self.assertTrue(checks['editorial.references']['evidence'])
        self.assertEqual(review['summary']['case_stages_needing_review'], 0)
        self.assert_equal_spans(text, review)

    def assert_equal_spans(self, text, review):
        self.assert_exact_spans(text, review)

    def test_problematic_case_flags_and_link_direction(self):
        text = 'Мы работали с Northwind. Продажи выросли на 35%. См. ссылки выше.\n\nhttps://example.com/cases'
        review = review_editorial(text, kind='case_study')
        checks = self.criteria(review)
        for key in ('entity_context','significance','rationale','agency','scope','references'):
            self.assertEqual(checks['editorial.'+key]['status'], 'needs_review', key)
        self.assert_exact_spans(text, review)
        fixed = review_editorial(text.replace('ссылки выше','ссылки ниже'), kind='case_study')
        self.assertFalse(self.criteria(fixed)['editorial.references']['issues'])
        self.assertGreater(review['summary']['case_stages_needing_review'], 0)

    def test_review_is_separate_from_style_index(self):
        text='Команда разработала отчёт. Результат оценили по данным.'
        pub=analyze_text(text,kind='publication').as_dict()
        case=analyze_text(text,kind='case_study').as_dict()
        self.assertEqual(pub['risk_percent'],case['risk_percent'])
        self.assertEqual(pub['findings'],case['findings'])
        self.assertEqual(len(case['editorial_review']['case_profile']),5)
        self.assertEqual(len(pub['editorial_review']['criteria']),10)
        self.assertTrue(case['review_required'])
        self.assertFalse(case['editorial_review']['publication_assessed'])
        self.assertTrue(any("case_study" in r['kinds'] for r in get_rule_sets()['conditional_rules']))

    def test_monitor_qualifications_and_repeats(self):
        text='Пациенты получили отчёт о новых результатах исследования.\n\nПациенты получили отчёт о новых результатах исследования.\n\nКачество выросло на 7.8%.'
        review=review_editorial(text,kind='article')
        checks=self.criteria(review)
        self.assertTrue(checks['editorial.purpose']['issues'])
        self.assertIn('7.8%',checks['editorial.scope']['issues'][0]['fragment'])
        self.assert_exact_spans(text,review)

    def test_quality_mcp_and_cli_case_route(self):
        text='Команда обнаружила проблему и разработала решение. После проверки результат вырос с 12% до 14%.'
        for report in (check_audience(text, kind='case_study'), mcp_analyze(text,kind='case_study'), check_audience_quality(text,kind='case_study')):
            self.assertEqual(len(report['editorial_review']['case_profile']),5)
        result=subprocess.run([sys.executable,'-m','neurotext_checker','--kind','case_study','--format','json'],
                              input=text,capture_output=True,encoding='utf-8',timeout=15,cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(result.returncode,0,result.stderr)
        payload=json.loads(result.stdout)
        if isinstance(payload,list): payload=payload[0]
        self.assertEqual(payload['kind'],'case_study')
        self.assertEqual(len(payload['editorial_review']['criteria']),10)


if __name__ == '__main__': unittest.main()
