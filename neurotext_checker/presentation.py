"""Conservative client-presentation copy candidates, with source offsets intact.

This helper never edits text and never treats missing evidence as positive evidence.
The caller chooses the presentation/landing mode and applies structured role masks.
"""
from __future__ import annotations

import re

_ABSENCE = re.compile(
    r"(?:нет\s+сопоставим(?:ой\s+статистики|ых\s+примеров)|"
    r"в\s+выборке\s+(?:пока\s+)?нет\s+подтвержд[её]нных\s+значений|"
    r"возможность\s+фильтра\s+не\s+установлена|"
    r"подтвержд[её]нная\s+доказательная\s+база\s+отсутствует)", re.I)
_VALIDATION = re.compile(
    r"(?:нет\s+проверенной\s+схемы\s+покупательского\s+фильтра\s+для\s+этой\s+оси|"
    r"(?:требуется|нужна)\s+проверка|"
    r"(?:поля|фильтры)\s+(?:не\s+прошли|не\s+прошедшие)\s+проверк[уи]\s+полезности|"
    r"(?:смысловой\s+допуск|очередь\s+проверки)|"
    r"данные,?\s+которым\s+требуется\s+проверка|"
    r"смысловой\s+допуск\s*:\s*очередь\s+проверки)", re.I)
_INSTRUCTION = re.compile(r"(?:следующее\s+действие\s*:\s*)?проверить\s+описания\s+и\s+фото(?:графии)?\s+товаров", re.I)
_REFERENCE = re.compile(
    r"(?:общий\s+набор\s+выше(?:\s+(?:плюс|минус|[+−-])\s+[^.!?\n:;]+)?|"
    r"все\s+фильтры\s+группы\s*\d+)", re.I)
_META = re.compile(r"\b(?:фраз[ауы]|формулировк[ауы]|пример|цитат[ауы]|правило|детектор|проверяющ\w*|"
                   r"распозна[её]т|обнаруживает|не\s+писать|не\s+пишите|не\s+используйте)\b", re.I)
_PROTECTED = re.compile(r'«[^»]*»|“[^”]*”|"[^"\n]*"|(?<!\w)‘[^’]*’|<blockquote\b[^>]*>.*?</blockquote>|^\s*>[^\n]*', re.I | re.S | re.M)
# Client copy should address its recipient directly. Matches are review-only:
# a separate third-party provider can still be legitimate in context.
_RECIPIENT = re.compile(
    r"\b(?:с\s+командой\s+партн[её]ра|"
    r"(?:систем[а-яё]*|команд[а-яё]*|API|PIM|фид[а-яё]*|каталог[а-яё]*)\s+партн[её]ра|"
    r"партн[её]р\s+(?:предоставит|передаст|должен|согласует))\b", re.I)
_RECIPIENT_META = re.compile(
    r"\b(?:правило|детектор|не\s+пишите|не\s+писать|формулировк[а-яё]*|"
    r"пример\s+(?:ошибки|фразы)|цитат[а-яё]*)\b", re.I)
_SAFE_ABSENCE = {"нет сопоставимой статистики", "нет сопоставимых примеров",
                 "в выборке нет подтверждённых значений", "в выборке пока нет подтверждённых значений"}
_DEPENDENT = re.compile(r"\s*(?:поэтому|следовательно|в\s+связи\s+с\s+этим|из-за\s+этого|так\s+что)\b", re.I)
_INFO = {
    "presentation.third-person-recipient": (3.5,
        "Адресат клиентского материала описан как сторонний партнёр. Проверьте, относится ли фраза к самой компании, которой адресован текст.",
        "Обратитесь прямо к читателю: ваш каталог, ваша PIM, ваши API. Назовите конкретный источник данных; упоминание отдельной третьей стороны сохраните по контексту."),
    "presentation.empty-evidence-section": (2.5, "Заголовок обещает сведения, но связанный блок содержит только пустую оговорку.",
        "Уберите пустой раздел целиком либо наполните его конкретными примерами."),
    "presentation.absence-placeholder": (3.0, "Пустая служебная оговорка не добавляет сведений для клиента.",
        "Удалите эту фразу и пустой блок. Содержательные ограничения и факты сохраните."),
    "presentation.internal-validation": (3.0, "В клиентский текст попал внутренний статус подготовки материала.",
        "Уберите внутренний статус из презентации; решение о проверке оставьте в рабочем процессе."),
    "presentation.internal-instruction": (2.5, "Текст обращён к составителю отчёта, а не к его читателю.",
        "Перенесите рабочее поручение из клиентского материала в задачи команды."),
    "presentation.unanchored-reference": (2.0, "Ссылка на набор выше или номер группы может сделать состав фильтров неоднозначным.",
        "Назовите базовый набор явно и покажите каждое отличие отдельно от остальных вариантов."),
}


def presentation_candidates(text: str, masked: str, structure: dict | None = None) -> list[dict]:
    """Return narrow whole-sentence candidates; only empty absence is deletable.

    Exact-match grammar deliberately preserves qualifiers, dates, quantities,
    cause/consequence clauses and operational errors rather than guessing whether
    an arbitrary negative sentence is useful.
    """
    if len(text) != len(masked):
        raise ValueError("masked must preserve source offsets")
    protected = [(m.start(), m.end()) for m in _PROTECTED.finditer(text)]
    found: list[dict] = []
    for match in _RECIPIENT.finditer(masked):
        if any(a < match.end() and match.start() < b for a, b in protected):
            continue
        begin = text.rfind("\n\n", 0, match.start())
        paragraph = text[begin + 2 if begin >= 0 else 0:match.end()]
        if _RECIPIENT_META.search(paragraph):
            continue
        identifier = "presentation.third-person-recipient"
        weight, explanation, suggestion = _INFO[identifier]
        found.append(dict(id=identifier, start=match.start(), end=match.end(),
                          weight=weight, explanation=explanation,
                          suggestion=suggestion, safe_delete=False))
    rules = (("presentation.absence-placeholder", _ABSENCE),
             ("presentation.internal-validation", _VALIDATION),
             ("presentation.internal-instruction", _INSTRUCTION),
             ("presentation.unanchored-reference", _REFERENCE))
    for segment in re.finditer(r"[^.!?;\n]+(?:[.!?;]+|$)", masked):
        raw = segment.group()
        left = re.match(r"[ \t]*(?:(?:#{1,6}|[-*+]|\d+[.)])[ \t]+)?", raw).end()
        right = len(raw.rstrip())
        start, end = segment.start() + left, segment.start() + right
        if start >= end or any(a < end and start < b for a, b in protected):
            continue
        value = masked[start:end]
        core = value.rstrip(".!?; \t")
        if not core:
            continue
        # Discussion/examples are context, not proposed client copy.
        paragraph_start = text.rfind("\n\n", 0, start)
        para = text[paragraph_start + 2 if paragraph_start >= 0 else 0:end]
        if _META.search(para):
            continue
        for identifier, pattern in rules:
            if pattern.fullmatch(core):
                if identifier == "presentation.absence-placeholder" and _DEPENDENT.match(masked[end:]):
                    break
                # Semicolons connect clauses; deleting either can remove the
                # stated reason for a limit even without an explicit connector.
                sentence_start = max(masked.rfind(".", 0, start), masked.rfind("!", 0, start), masked.rfind("?", 0, start), masked.rfind("\n", 0, start)) + 1
                sentence_end = re.search(r"[.!?\n]", masked[end:])
                bound_end = end + sentence_end.end() if sentence_end else len(masked)
                has_semicolon = ";" in masked[sentence_start:bound_end]
                weight, explanation, suggestion = _INFO[identifier]
                found.append(dict(id=identifier, start=start, end=end, weight=weight,
                                  explanation=explanation, suggestion=suggestion,
                                  safe_delete=(identifier == "presentation.absence-placeholder" and
                                               not has_semicolon and
                                               re.sub(r"\s+", " ", core.lower()) in _SAFE_ABSENCE)))
                break
    # A generic next-action heading is a problem only next to its actual internal
    # instruction, within the same explicitly submitted context.
    if structure:
        blocks = structure.get("blocks", [])
        for i, block in enumerate(blocks[:-1]):
            if block.get("role") != "subheading" or not re.fullmatch(r"\s*следующее\s+действие\s*[:.]?\s*", block.get("text", ""), re.I):
                continue
            sibling = blocks[i + 1]
            if sibling.get("context_id", "default") != block.get("context_id", "default"):
                continue
            if sibling.get("role") not in {"body", "instruction"}:
                continue
            if any(f["id"] == "presentation.internal-instruction" and
                   sibling["start"] <= f["start"] < f["end"] <= sibling["end"] for f in found):
                identifier = "presentation.internal-instruction"
                weight, explanation, suggestion = _INFO[identifier]
                found.append(dict(id=identifier, start=block["start"], end=block["end"],
                                  weight=weight, explanation=explanation, suggestion=suggestion, safe_delete=False))
    if structure:
        blocks = structure.get("blocks", [])
        evidence_headings = {"использование в других магазинах", "сопоставимые примеры",
                             "товары и цитаты", "значения фильтра"}
        for i, block in enumerate(blocks[:-1]):
            if block.get("role") != "subheading" or block.get("text", "").strip().rstrip(":").lower() not in evidence_headings:
                continue
            sibling = blocks[i + 1]
            context = block.get("context_id", "default")
            if sibling.get("role") != "body" or sibling.get("context_id", "default") != context:
                continue
            # This structural cue needs the entire direct body to be empty;
            # two statements, a qualifier or a second source block is not empty.
            body = sibling.get("text", "").strip()
            body_candidates = [f for f in found if sibling["start"] <= f["start"] < f["end"] <= sibling["end"]]
            empty = body in {"—", "–", "-"} or (
                len(body_candidates) == 1 and body_candidates[0]["id"] == "presentation.absence-placeholder"
                and body_candidates[0]["safe_delete"]
                and body_candidates[0]["start"] == sibling["start"] + len(sibling["text"]) - len(sibling["text"].lstrip())
                and body_candidates[0]["end"] == sibling["end"] - len(sibling["text"]) + len(sibling["text"].rstrip()))
            others = [b for b in blocks if b is not sibling and b is not block
                      and b.get("context_id", "default") == context
                      and b.get("role") in {"body", "instruction"} and b.get("text", "").strip()]
            if not empty or others:
                continue
            # The supplied mask is authoritative for protected source material.
            if not masked[block["start"]:block["end"]].strip():
                continue
            if any(a < block["end"] and block["start"] < b for a, b in protected):
                continue
            identifier = "presentation.empty-evidence-section"
            weight, explanation, suggestion = _INFO[identifier]
            found.append(dict(id=identifier, start=block["start"], end=block["end"],
                              weight=weight, explanation=explanation, suggestion=suggestion, safe_delete=False))
    return sorted(found, key=lambda f: (f["start"], f["end"], f["id"]))


def presentation_rule_catalog() -> list[dict]:
    """Expose the actual engine-owned checks without making them editable regexes."""
    return [{"id": identifier, "category": "клиентская подача", "weight": info[0],
             "explanation": info[1], "suggestion": info[2], "source": "engine",
             "kinds": ["landing", "presentation"], "mutable": False,
             "automatic_edit": "whitelisted_absence_only" if identifier == "presentation.absence-placeholder" else "review"}
            for identifier, info in _INFO.items()]
