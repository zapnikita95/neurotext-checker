import unittest

from neurotext_checker.audience_review import review_narrative
from neurotext_checker.engine import analyze_text


UNCLEAR = (
    "# Банка растёт\n\n"
    "Родитель заранее составляет список домашних дел и назначает награды. "
    "Ребёнок отмечает сделанное на телефоне, получает звёзды и складывает их в банку.\n\n"
    "---\n\n# Призы\n\nЗа выполненные дела ребёнок получает медали и призы."
)
CLEAR = (
    "# Семейная игра: ребёнок получает очки за уборку\n\n"
    "Родитель заранее составляет список домашних дел и назначает награды. "
    "Ребёнок отмечает сделанное на телефоне, получает звёзды и накапливает их в виртуальной копилке очков.\n\n"
    "---\n\n# Награды за выполненные дела\n\nЗа выполненные дела ребёнок получает медали и призы."
)


class ReaderComprehensionTests(unittest.TestCase):
    def test_presentation_can_be_unclear_with_zero_style_risk(self):
        before = analyze_text(UNCLEAR, kind="presentation")
        after = analyze_text(CLEAR, kind="presentation")
        self.assertEqual((before.risk_percent, after.risk_percent), (0, 0))
        self.assertEqual(before.stranger_briefing.verdict, "нет")
        self.assertEqual(after.stranger_briefing.verdict, "да")
        self.assertIn("briefing.opaque-heading", {gap.id for gap in before.stranger_briefing.gaps})
        self.assertFalse(after.stranger_briefing.gaps)

    def test_landing_mode_also_checks_context_and_headings(self):
        before = analyze_text(UNCLEAR, kind="landing")
        after = analyze_text(CLEAR, kind="landing")
        self.assertEqual(before.stranger_briefing.kind, "landing")
        self.assertEqual(before.stranger_briefing.verdict, "нет")
        self.assertEqual(after.stranger_briefing.verdict, "да")
        self.assertIsNone(analyze_text(UNCLEAR, kind="article").stranger_briefing)

    def test_publication_mode_flags_staged_reversal(self):
        text = (
            "Пока мы перебирали варианты, всё выглядело убедительно. "
            "Когда дошло до запуска, оказалось, что ничего не подошло."
        )
        publication = analyze_text(text, kind="publication")
        article = analyze_text(text, kind="article")
        self.assertIn("publication.staged-reversal", {f.id for f in publication.findings})
        self.assertNotIn("publication.staged-reversal", {f.id for f in article.findings})

    def test_narrative_review_locates_unexplained_references(self):
        before = review_narrative(
            "Он вспоминает разрыв.\n\nНо дослушай до Марины. Название приобретает новый смысл."
        )
        after = review_narrative(
            "Герой песни вспоминает разрыв. Певица Марина исполняет второй куплет и объясняет причину конфликта. "
            "Название «Два голоса» относится к двум взглядам на одну историю."
        )
        self.assertEqual({gap.id for gap in before.gaps}, {
            "audience.unanchored-pronoun",
            "audience.unintroduced-name",
            "audience.vague-title",
        })
        self.assertFalse(after.gaps)
        self.assertEqual(after.status, "manual-review-required")


if __name__ == "__main__":
    unittest.main()
