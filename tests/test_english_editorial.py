"""Regression controls for the English catalog and contextual rules."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from neurotext_checker.engine import (
    analyze_text, custom_rules_path, get_rule_sets, load_rules,
    resolve_language, save_custom_rules,
)


class EnglishEditorialTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        folder = Path(self.directory.name)
        self.ru_path = folder / "ru.json"
        self.en_path = folder / "en.json"
        environment = patch.dict(os.environ, {
            "NEUROTEXT_RULES_PATH": str(self.ru_path),
            "NEUROTEXT_RULES_PATH_EN": str(self.en_path),
        })
        environment.start()
        self.addCleanup(environment.stop)

    def ids(self, text, **kwargs):
        return {finding.id for finding in analyze_text(text, **kwargs).findings}

    def test_examples_and_source_offsets(self):
        examples = {
            "en.empty-intro": "In today's fast-paced world, developers need good tools.",
            "en.canned-explainer": "Let's dive into the issue of choosing a file format.",
            "en.intro-disclaimer": "It is important to note that the cache uses 20 MB.",
            "en.stock-contrast": "This is not just a tool, but a transformative journey.",
            "en.inflated-metaphor": "That result is a testament to the power of collaboration.",
            "en.marketing-claim": "Our tool offers a seamless and intuitive experience.",
            "en.generic-takeaway": "In conclusion, it is clear that testing matters.",
            "en.ai-self-explanation": "This guide will delve into the subject of monitoring.",
            "en.paired-adjectives": "The company built a robust and scalable solution.",
            "en.structure.repetitive-cadence": "Faster. Smarter. Better.",
        }
        for rule, phrase in examples.items():
            with self.subTest(rule=rule):
                value = "Header\n\n" + phrase
                result = analyze_text(value)
                self.assertEqual(result.language, "en")
                finding = next(item for item in result.findings if item.id == rule)
                self.assertEqual(finding.fragment, value[finding.start:finding.end])
                self.assertEqual(finding.line, 3)
                self.assertEqual(finding.column, finding.start - len("Header\n\n") + 1)
                self.assertTrue(finding.explanation and finding.suggestion)

    def test_ordinary_words_and_factual_claims_do_not_trigger(self):
        examples = [
            "Moreover, we tested the fix on Linux. Furthermore, the service accepts files.",
            "The parser is robust. It handled 200 malformed files without crashing.",
            "The surgeon began to delve into the tissue during the extraction.",
            "The effective range of this radio is 30 km, but only outdoors.",
            "The export includes not just scenes but also props.",
            "Note the date on the package before opening it.",
            "Start. Pause. Stop.",
            "In conclusion, the checksum matches the original file.",
            "We measured latency at 12 ms with 20 active clients.",
            "The developer will click Save after entering the invoice number.",
            "The robust and scalable solution handles 500 requests per second.",
        ]
        for value in examples:
            with self.subTest(value=value):
                self.assertEqual(self.ids(value, language="en"), set())

    def test_code_and_quoted_examples_are_preserved_and_ignored(self):
        value = (
            "The editor discusses recurring stock phrases.\n"
            'The phrase "in today\'s fast-paced world" appears in the example.\n'
            "She wrote ‘a shining example of innovation’ in her notes.\n"
            "The prompt is `as an AI language model`.\n"
            "> Let's dive into the details.\n"
            "```txt\nOur tool offers a seamless and intuitive experience.\n```\n"
            "In today's fast-paced world, the new release is available."
        )
        result = analyze_text(value, language="en")
        self.assertEqual([f.id for f in result.findings], ["en.empty-intro"])
        self.assertEqual(result.findings[0].start, value.rindex("In today's fast-paced world"))

    def test_language_selection_and_custom_catalog_isolation(self):
        self.assertEqual(resolve_language("The cache is cleared every hour."), "en")
        self.assertEqual(resolve_language("Проверяем сервис OpenAI и GitHub."), "ru")
        self.assertEqual(resolve_language("Новый интерфейс. Download and save."), "ru")
        self.assertEqual(resolve_language("The tool sends a request to Яндекс every day."), "en")
        self.assertEqual(resolve_language(""), "ru")
        quoted = analyze_text('"In today\'s fast-paced world."')
        self.assertEqual(quoted.language, "en")
        self.assertEqual(quoted.findings, ())
        self.assertEqual(analyze_text("Some text.", language="ru").language, "ru")
        with self.assertRaises(ValueError):
            analyze_text("Some text.", language="fr")
        self.assertEqual(custom_rules_path(), self.ru_path)
        self.assertEqual(custom_rules_path(language="en"), self.en_path)
        item = {"id": "custom.example", "category": "custom", "pattern": "secret template",
                "weight": 2, "explanation": "Example", "suggestion": "Revise"}
        save_custom_rules([item], language="en")
        self.assertEqual(json.loads(self.en_path.read_text())["language"], "en")
        self.assertFalse(self.ru_path.exists())
        self.assertIn("custom.example", self.ids("This is a secret template."))
        self.assertNotIn("custom.example", {rule.id for rule in load_rules()})
        self.assertEqual(get_rule_sets(language="en")["custom"][0]["id"], "custom.example")
        self.assertEqual(get_rule_sets()["custom"], [])

    def test_cadence_requires_context(self):
        self.assertIn("en.structure.repetitive-cadence", self.ids("No setup. No friction. No limits."))
        for value in ("# Faster. Smarter. Better.", "- Faster. Smarter. Better.",
                      "Faster.\nSmarter.\nBetter.", "The service was ready. It ran. We left."):
            self.assertNotIn("en.structure.repetitive-cadence", self.ids(value, language="en"))

    def test_portfolio_requires_reader_facing_information(self):
        value = "The audio hash matched the production manifest. The transcript was verified against the archival manifest."
        result = analyze_text(value, language="en", kind="presentation")
        self.assertIsNone(result.stranger_briefing)
        self.assertEqual({item.id for item in result.findings}, {"en.presentation.internal-qa"})
        self.assertNotIn("en.presentation.internal-qa", self.ids(value, kind="article"))
        for technical in ("We use a SHA-256 hash to identify uploaded audio and prevent duplicate processing.",
                          "Each audio file is listed in a signed manifest that the client validates before playback."):
            self.assertNotIn("en.presentation.internal-qa", self.ids(technical, kind="presentation"))

    def test_same_form_ui_and_useful_instructions(self):
        document = {"context": {"surface": "ui"}, "blocks": [
            {"id": "head", "role": "subheading", "text": "Explained in simple terms", "context_id": "form"},
            {"id": "button", "role": "button", "text": "Upload file", "context_id": "form"},
            {"id": "intro", "role": "instruction", "text": 'To upload a file, click the "Upload file" button.', "context_id": "form"},
            {"id": "limit", "role": "instruction", "text": "Click Upload file after selecting a PDF under 10 MB.", "context_id": "form"},
            {"id": "other", "role": "instruction", "text": "Click Upload file.", "context_id": "different"},
        ]}
        report = analyze_text(document=document, language="en")
        findings = {item.id: item for item in report.findings}
        self.assertEqual(set(findings), {"en.structure.ui-aisplaining", "en.structure.heading-aisplaining"})
        duplicate = findings["en.structure.ui-aisplaining"]
        self.assertEqual(duplicate.block_id, "intro")
        self.assertEqual(duplicate.block_start, 0)
        self.assertEqual(duplicate.block_end, len(document["blocks"][2]["text"]))
        self.assertTrue(duplicate.fragment.endswith("button."))
        self.assertNotIn("en.structure.ui-aisplaining", self.ids("Click the Upload file button."))


if __name__ == "__main__":
    unittest.main()
