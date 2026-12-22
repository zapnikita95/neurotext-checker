import unittest
from neurotext_checker.engine import analyze_text, get_rule_sets

RULE = "presentation.third-person-recipient"


class RecipientAddressTests(unittest.TestCase):
    def hits(self, text, kind="presentation", **kwargs):
        return [f for f in analyze_text(text, kind=kind, **kwargs).findings if f.id == RULE]

    def test_original_failure_and_offsets(self):
        text = "Формат обмена и поля согласуем с командой партнёра."
        found = self.hits(text)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].fragment, "с командой партнёра")
        self.assertEqual(text[found[0].start:found[0].end], found[0].fragment)

    def test_data_source_labels_and_action(self):
        for text in ("Системы партнёра", "Фид / PIM партнера", "API партнёра возвращает остатки.", "Партнёр предоставит каталог."):
            with self.subTest(text=text):
                self.assertTrue(self.hits(text))
                self.assertTrue(self.hits(text, kind="landing"))

    def test_direct_recipient_and_distinct_third_party(self):
        for text in ("Согласуем с вашей командой состав API.", "Ваш фид наполняет поисковый индекс.",
                     "Товары для дома · ваш каталог", "Служба доставки получает адрес логистического партнёра."):
            self.assertEqual(self.hits(text), [], text)

    def test_quotes_code_meta_and_default_article_are_preserved(self):
        for text in ('«Системы партнёра»', '`API партнёра`', 'Не пишите: системы партнёра.',
                     'Правило проверяет обращение с командой партнёра.'):
            self.assertEqual(self.hits(text), [], text)
        self.assertEqual(self.hits("Системы партнёра", kind="article"), [])

    def test_structured_source_mask_and_block_offsets(self):
        document = {"blocks": [
            {"id": "source", "role": "body", "text": "«API партнёра»"},
            {"id": "copy", "role": "body", "text": "Системы партнёра"}]}
        result = self.hits(None, document=document)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].block_id, "copy")
        self.assertEqual(result[0].block_start, 0)

    def test_catalog_exposes_review_only_rule(self):
        rules = get_rule_sets()["conditional_rules"]
        rule = next(r for r in rules if r["id"] == RULE)
        self.assertEqual(rule["automatic_edit"], "review")
        self.assertEqual(rule["kinds"], ["landing", "presentation"])
