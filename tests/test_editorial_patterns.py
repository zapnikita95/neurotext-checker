import unittest

from neurotext_checker.engine import analyze_text


class EditorialPatternTests(unittest.TestCase):
    def test_clear_factual_prose_remains_unflagged(self):
        report = analyze_text(
            "Во вторник команда исправила ошибку импорта. "
            "Повторный запуск обработал 80 строк."
        )
        self.assertEqual(report.risk_percent, 0)
        self.assertFalse(report.findings)

    def test_recurring_rhetorical_patterns_have_exact_source_fragments(self):
        text = (
            "Стоит отметить, что это уникальное решение. "
            "Это не просто проверка, а настоящий прорыв. "
            "Без установки. Без сложностей."
        )
        report = analyze_text(text)
        findings = {finding.id: finding for finding in report.findings}
        expected = {
            "worth_noting": "Стоит отметить, что",
            "style_not_simply_but": "не просто проверка, а",
            "structure.block-cohesion": "Без установки. Без сложностей.",
        }
        for rule_id, fragment in expected.items():
            with self.subTest(rule_id=rule_id):
                finding = findings[rule_id]
                self.assertEqual(finding.fragment, fragment)
                self.assertEqual(text[finding.start:finding.end], fragment)
        self.assertGreater(report.risk_percent, 0)
        self.assertTrue(report.as_dict()['review_required'])
        self.assertFalse(report.as_dict()['publication_assessed'])

    def test_structured_ui_checks_redundant_explanation_in_context(self):
        document = {
            "context": {"surface": "ui"},
            "blocks": [
                {"id": "heading", "role": "title", "text": "Загрузка файла"},
                {
                    "id": "helper",
                    "role": "body",
                    "context_id": "upload",
                    "text": "Чтобы загрузить файл, нажмите кнопку загрузки файла.",
                },
                {"id": "button", "role": "button", "context_id": "upload", "text": "Загрузить файл"},
            ],
        }
        report = analyze_text(document=document)
        finding = next(f for f in report.findings if f.id == "structure.ui-aisplaining")
        self.assertEqual(finding.block_id, "helper")
        self.assertEqual(finding.role, "body")
        self.assertEqual(document["blocks"][1]["text"][finding.block_start:finding.block_end], finding.fragment)
        document["blocks"][1]["text"] = "Допустимый размер файла: до 10 МБ."
        control = analyze_text(document=document)
        self.assertNotIn("structure.ui-aisplaining", {f.id for f in control.findings})


if __name__ == "__main__":
    unittest.main()
