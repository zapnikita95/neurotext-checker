from __future__ import annotations

import dataclasses
import difflib
import json
import math
import os
import re
from importlib import resources
from pathlib import Path
from typing import Iterable, Sequence


WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+(?:-[A-Za-zА-Яа-яЁё0-9]+)*")
SUPPORTED_SUFFIXES = {".md", ".txt", ".html", ".htm"}
STOPWORDS = {
    "а", "без", "бы", "быть", "в", "во", "вот", "все", "всё", "вы", "да", "для", "до",
    "его", "ее", "её", "если", "есть", "еще", "ещё", "же", "за", "и", "из", "или", "их",
    "к", "как", "ко", "ли", "между", "мы", "на", "над", "надо", "не", "нет", "ни", "нужно",
    "о", "об", "он", "она", "они", "оно", "от", "по", "под", "при", "про", "с", "со",
    "так", "там", "те", "тем", "то", "только", "тут", "ты", "у", "уже", "чем", "через",
    "что", "чтобы", "этот", "эта", "эти", "это", "я",
}
CONNECTOR_RE = re.compile(
    r"^(?:это|так|поэтому|потому|тогда|здесь|если|когда|который|которая|которые|"
    r"а|но|и|зато|также|ещё|еще|этот|эта|эти|те|тот|та|он|она|они|его|её|ее|их|"
    r"такой|такая|таким|ведь|именно|значит|затем|дальше|после|сначала|притом|"
    r"причём|причем|кроме|однако|иначе|на эти|этими|тем самым|потому что|"
    r"из-за|за счёт|за счет|в итоге|в результате|то есть)\b",
    re.IGNORECASE,
)
NEWS_RE = re.compile(
    r"\b(?:состоится|сообщает|заявил\w*|объявил\w*|рубл\w+|согласно)\b|"
    r"\b\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\b|"
    r"https?://",
    re.IGNORECASE,
)
STEM_SUFFIXES = (
    "иями", "ами", "ями", "ого", "ему", "ому", "ыми", "ими", "ией", "иям", "иях",
    "ах", "ях", "ов", "ев", "ей", "ой", "ых", "их", "ам", "ям", "ом", "ем",
    "ую", "юю", "ая", "яя", "ое", "ее", "ые", "ие", "ть", "ти", "ла", "ло", "ли",
    "ет", "ют", "ат", "ит", "ыл", "ий", "ый",
)


@dataclasses.dataclass(frozen=True)
class Rule:
    id: str
    category: str
    pattern: str
    weight: float
    explanation: str
    suggestion: str
    enabled: bool = True
    source: str = "builtin"

    @classmethod
    def from_dict(cls, value: dict[str, object], source: str) -> "Rule":
        rule_id = str(value.get("id", "")).strip()
        pattern = str(value.get("pattern", "")).strip()
        if not re.fullmatch(r"[a-z0-9_.-]{3,80}", rule_id):
            raise ValueError(f"invalid rule id: {rule_id!r}")
        if not pattern or len(pattern) > 1200:
            raise ValueError(f"invalid pattern for {rule_id}")
        try:
            re.compile(pattern, re.IGNORECASE | re.DOTALL)
        except re.error as exc:
            raise ValueError(f"invalid pattern for {rule_id}: {exc}") from exc
        weight = float(value.get("weight", 0))
        if not 0 < weight <= 10:
            raise ValueError(f"weight for {rule_id} must be in (0, 10]")
        return cls(
            id=rule_id,
            category=str(value.get("category", "прочее")).strip() or "прочее",
            pattern=pattern,
            weight=weight,
            explanation=str(value.get("explanation", "Проверьте формулировку.")).strip(),
            suggestion=str(value.get("suggestion", "Перепишите конкретнее.")).strip(),
            enabled=bool(value.get("enabled", True)),
            source=source,
        )

    def as_dict(self) -> dict[str, object]:
        value = dataclasses.asdict(self)
        value.pop("source", None)
        return value


@dataclasses.dataclass(frozen=True)
class Finding:
    id: str
    category: str
    weight: float
    start: int
    end: int
    line: int
    column: int
    fragment: str
    context: str
    explanation: str
    suggestion: str
    rule_source: str
    block_id: str | None = None
    role: str | None = None
    block_start: int | None = None
    block_end: int | None = None

    def as_dict(self) -> dict[str, object]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class Report:
    source: str
    risk_percent: int
    coverage_percent: int
    label: str
    analyzed_words: int
    analyzed_characters: int
    findings: tuple[Finding, ...]
    category_scores: dict[str, float]
    disclaimer: str = "Это индекс риска шаблонного стиля, а не вероятность авторства ИИ."
    kind: str = "article"
    stranger_briefing: object | None = None
    audience_review: object | None = None
    structure: dict | None = None
    language: str = "ru"

    def as_dict(self) -> dict[str, object]:
        briefing = self.stranger_briefing
        briefing_dict = briefing.as_dict() if briefing is not None and hasattr(briefing, "as_dict") else briefing
        lost = isinstance(briefing_dict, dict) and briefing_dict.get("verdict") not in (None, "да")
        audience_needs_review = False
        if self.audience_review is not None:
            verdict = self.audience_review.reader_verdict
            audience_needs_review = bool(self.audience_review.gaps) or verdict is None or verdict.get("verdict") != "clear"
        return {
            "schema_version": 1,
            **dataclasses.asdict(self),
            "findings": [finding.as_dict() for finding in self.findings],
            "stranger_briefing": briefing_dict,
            "review_required": bool(self.findings) or lost or audience_needs_review,
            "publication_assessed": False,
        }


def _catalog_language(language: str) -> str:
    if not isinstance(language, str) or language not in {"ru", "en"}:
        raise ValueError("catalog language must be ru or en")
    return language


def builtin_rules_path(*, language: str = "ru") -> Path:
    language = _catalog_language(language)
    return Path(str(resources.files("neurotext_checker.rules").joinpath(f"builtin.{language}.json")))


def custom_rules_path(*, language: str = "ru") -> Path:
    language = _catalog_language(language)
    variable = "NEUROTEXT_RULES_PATH" if language == "ru" else "NEUROTEXT_RULES_PATH_EN"
    configured = os.environ.get(variable, "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return Path.home() / ".neurotext-checker" / f"custom.{language}.json"


def _load_rule_file(path: Path, source: str, required: bool) -> list[Rule]:
    if not path.exists():
        if required:
            raise FileNotFoundError(path)
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    values = payload.get("rules", []) if isinstance(payload, dict) else payload
    if not isinstance(values, list):
        raise ValueError(f"rules must be a list in {path}")
    return [Rule.from_dict(item, source) for item in values]


def load_rules(custom_path: Path | None = None, *, language: str = "ru") -> tuple[Rule, ...]:
    builtin = _load_rule_file(builtin_rules_path(language=language), "builtin", required=True)
    custom = _load_rule_file(custom_path or custom_rules_path(language=language), "custom", required=False)
    merged: dict[str, Rule] = {rule.id: rule for rule in builtin}
    for rule in custom:
        merged[rule.id] = rule
    return tuple(merged.values())


def save_custom_rules(values: Sequence[dict[str, object]], path: Path | None = None, *, language: str = "ru") -> Path:
    language = _catalog_language(language)
    destination = path or custom_rules_path(language=language)
    parsed = [Rule.from_dict(value, "custom") for value in values]
    if len({rule.id for rule in parsed}) != len(parsed):
        raise ValueError("custom rule ids must be unique")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(
        json.dumps({"version": 1, "language": language, "rules": [rule.as_dict() for rule in parsed]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(destination)
    return destination


def get_rule_sets(custom_path: Path | None = None, *, language: str = "ru") -> dict[str, list[dict[str, object]]]:
    builtin = _load_rule_file(builtin_rules_path(language=language), "builtin", required=True)
    custom = _load_rule_file(custom_path or custom_rules_path(language=language), "custom", required=False)
    if language == "en":
        from .english_style import conditional_rule_catalog
        return {"builtin": [rule.as_dict() for rule in builtin], "custom": [rule.as_dict() for rule in custom],
                "conditional_rules": conditional_rule_catalog()}
    from .presentation import presentation_rule_catalog
    publication = [
        {**rule.as_dict(), "source": rule.source, "kinds": ["publication"],
         "mutable": False, "automatic_edit": "review"}
        for rule in (_STAGED_REVERSAL_RULE, _VAGUE_STUDY_BRIDGE_RULE)
    ]
    return {"builtin": [rule.as_dict() for rule in builtin], "custom": [rule.as_dict() for rule in custom],
            "conditional_rules": [*presentation_rule_catalog(), *publication]}


def _mask_ignored(text: str) -> str:
    masked = list(text)

    def blank(match: re.Match[str]) -> None:
        for index in range(match.start(), match.end()):
            if masked[index] != "\n":
                masked[index] = " "

    patterns = (
        r"\A---\s*\n.*?\n---\s*(?:\n|\Z)",
        r"```.*?```|~~~.*?~~~",
        r"(?<!`)(`+)(?!`)[^\n]*?(?<!`)\1(?!`)",
        r'https?://[^\s)>"\']+',
        r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>",
        r"<(?!\s*(?:встав(?:ьте|ить)|укажите|добавьте)\b)[^>]+>",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE | re.DOTALL):
            blank(match)
    return "".join(masked)


def resolve_language(text: str, language: str = "auto") -> str:
    """Choose a single editorial catalog. Cyrillic-rich mixed prose keeps Russian rules."""
    if language != "auto":
        return _catalog_language(language)
    # Ignore implementation names in code and quoted examples when choosing
    # the prose language. Ambiguous and empty inputs retain the legacy default.
    from .english_style import mask_english_quotations
    unquoted = _mask_ignored(text)
    prose = mask_english_quotations(unquoted)
    russian = len(re.findall(r"[А-Яа-яЁё]+", prose))
    english = len(re.findall(r"[A-Za-z]+", prose))
    # A submission consisting entirely of quoted text can still be assigned
    # its language even though the quoted examples will not generate findings.
    if not russian and not english:
        russian = len(re.findall(r"[А-Яа-яЁё]+", unquoted))
        english = len(re.findall(r"[A-Za-z]+", unquoted))
    if english and not russian:
        return "en"
    if english >= 6 and russian / max(1, russian + english) < 0.2:
        return "en"
    return "ru"


def _line_column(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    previous_newline = text.rfind("\n", 0, offset)
    return line, offset - previous_newline


def _context(text: str, start: int, end: int) -> str:
    left = max(text.rfind("\n", 0, start), text.rfind(". ", 0, start))
    left = max(0, left + (2 if text[left:left + 2] == ". " else 1))
    right_candidates = [value for value in (text.find("\n", end), text.find(". ", end)) if value >= 0]
    right = min(right_candidates) + 1 if right_candidates else min(len(text), end + 120)
    return re.sub(r"\s+", " ", text[left:right].strip())[:320]


def _finding(text: str, start: int, end: int, rule: Rule) -> Finding:
    line, column = _line_column(text, start)
    return Finding(
        id=rule.id,
        category=rule.category,
        weight=rule.weight,
        start=start,
        end=end,
        line=line,
        column=column,
        fragment=re.sub(r"\s+", " ", text[start:end]).strip(),
        context=_context(text, start, end),
        explanation=rule.explanation,
        suggestion=rule.suggestion,
        rule_source=rule.source,
    )


def _sentences(masked: str) -> list[tuple[int, int]]:
    """Return raw offsets, keeping decimals, initials and abbreviations intact."""
    protected = set()
    for match in re.finditer(r"\d+\.\d+|\b[A-ZА-ЯЁ]\.\s*(?=[A-ZА-ЯЁ])|\b(?:т\.\s*[едк]\.|т\.\s*п\.|др\.|г\.|гг\.|им\.|рис\.|стр\.|см\.)", masked, re.IGNORECASE):
        protected.update(index for index in range(match.start(), match.end()) if masked[index] == ".")
    for match in re.finditer(r"«[^»\n]{1,140}»|\"[^\"\n]{1,140}\"", masked):
        quoted = match.group()[1:-1]
        # Short entity names may have a subtitle; quoted multi-sentence prose
        # should retain its own sentence boundaries.
        before = masked[max(0, match.start() - 60):match.start()]
        explicit_title = re.search(
            r"\b(?:фильм[ауы]?|картин[ауы]|сериал[ауы]?|книг[ауы]|роман[ауы]?|"
            r"песн[яию]|альбом[ауы]?|название|спектакл[ьяю])\s*[:—-]?\s*$",
            before, re.IGNORECASE,
        )
        if (quoted.count(".") == 1 or explicit_title) and not re.search(r"[.!?]$|[!?]", quoted):
            protected.update(index for index in range(match.start(), match.end()) if masked[index] == ".")
    spans: list[tuple[int, int]] = []
    start = 0
    for match in re.finditer(r"[.!?]+[\"»”)]*|\n|$", masked):
        if match.group().startswith(".") and match.start() in protected:
            continue
        # Dotted names such as «П.И.М.» and model versions are not sentences.
        if match.group().startswith(".") and match.end() < len(masked) and not masked[match.end()].isspace():
            continue
        end = match.end() if match.group() != "\n" else match.start()
        left = start
        while left < end and masked[left].isspace():
            left += 1
        if WORD_RE.search(masked[left:end]):
            spans.append((left, end))
        start = match.end()
    return spans


def _is_prose(masked: str, start: int) -> bool:
    line_start = masked.rfind("\n", 0, start) + 1
    return not re.match(r"\s*(?:[#>|]|[-*+]\s|\d+[.)]\s)", masked[line_start:])


def _plain_heading(content: str) -> str:
    content = re.sub(r"<[^>]+>", " ", content)
    content = re.sub(r"[ \t]+#+\s*$", "", content)
    return re.sub(r"\s+", " ", content).strip()


def _heading_has_sentence_period(content: str) -> bool:
    stripped = re.sub(r"«[^»]*»|\"[^\"]*\"|“[^”]*”", "", content)
    stripped = re.sub(r"\d+\.\d+", "", stripped)
    stripped = stripped.replace("...", "")
    return "." in stripped


def _heading_findings(text: str) -> list[Finding]:
    """Periods turn a title into a poster slogan. Quoted film titles stay allowed."""
    output: list[Finding] = []
    rule = Rule(
        "structure.heading-period",
        "машинный ритм",
        "",
        3.0,
        "В заголовке стоит точка. Короткие рубленые фразы с точкой — типичный слоган нейротекста.",
        "Уберите точку из заголовка. Если там две мысли, оставьте одну или свяжите их без точки.",
        source="engine",
    )
    patterns = (
        re.compile(r"(?m)^(#{1,6})[ \t]+(.+?)[ \t]*$"),
        re.compile(r"(?is)<h([1-6])\b[^>]*>(.*?)</h\1>"),
    )
    for pattern in patterns:
        for match in pattern.finditer(text):
            raw = match.group(2) if pattern.groups >= 2 else match.group(1)
            visible = _plain_heading(raw)
            if visible and _heading_has_sentence_period(visible):
                output.append(_finding(text, match.start(), match.end(), rule))
    return output


def _staccato_findings(text: str, masked: str) -> list[Finding]:
    """Two or more adjacent micro-sentences: «Без установки. QR на телефон.»"""
    rule = Rule(
        "structure.staccato-slogans",
        "машинный ритм",
        "",
        3.0,
        "Подряд идут слишком короткие рубленые фразы. Такой ритм часто имитирует постер или CTA нейротекста.",
        "Свяжите мысли в одно нормальное предложение или оставьте одну короткую фразу, а не пачку.",
        source="engine",
    )
    prose = [(start, end) for start, end in _sentences(masked) if _is_prose(masked, start)]
    output: list[Finding] = []
    index = 0
    while index < len(prose):
        start, end = prose[index]
        if len(WORD_RE.findall(masked[start:end])) > 4:
            index += 1
            continue
        run_end = end
        next_index = index + 1
        count = 1
        while next_index < len(prose):
            following_start, following_end = prose[next_index]
            if len(WORD_RE.findall(masked[following_start:following_end])) > 4:
                break
            gap = masked[run_end:following_start]
            if gap.count("\n") > 2:
                break
            original_gap = text[run_end:following_start]
            if re.search(r"</(?:p|h[1-6]|li|div|dt|dd|blockquote|figcaption)>|<(?:p|h[1-6]|li|div|dt|dd|br)\b", original_gap, re.IGNORECASE):
                break
            run_end = following_end
            count += 1
            next_index += 1
        if count >= 2:
            output.append(_finding(text, start, run_end, rule))
            index = next_index
        else:
            index += 1
    return output


def _stem(word: str) -> str:
    folded = word.lower().replace("ё", "е")
    for suffix in STEM_SUFFIXES:
        if len(folded) > len(suffix) + 3 and folded.endswith(suffix):
            return folded[: -len(suffix)]
    return folded


def _content_stems(sentence: str) -> set[str]:
    stems: set[str] = set()
    for token in WORD_RE.findall(sentence):
        folded = token.lower().replace("ё", "е")
        if folded in STOPWORDS or folded.isdigit() or len(folded) < 4:
            continue
        stems.add(_stem(folded))
    return stems


def _block_spans(text: str, *, include_article_container: bool = True) -> list[tuple[int, int]]:
    tags = "p|dd|li|article|blockquote" if include_article_container else "p|dd|li|blockquote"
    html_blocks = list(re.finditer(rf"(?is)<({tags})\b[^>]*>(.*?)</\1>", text))
    if html_blocks:
        return [(match.start(2), match.end(2)) for match in html_blocks if WORD_RE.search(match.group(2))]
    spans: list[tuple[int, int]] = []
    start = 0
    for match in re.finditer(r"\n[ \t]*\n+", text):
        if WORD_RE.search(text[start:match.start()]):
            spans.append((start, match.start()))
        start = match.end()
    if WORD_RE.search(text[start:]):
        spans.append((start, len(text)))
    return spans


def _prose_in_block(masked: str, sentences: list[tuple[int, int]], block_start: int, block_end: int) -> list[tuple[int, int]]:
    return [
        (start, end)
        for start, end in sentences
        if block_start <= start < block_end and _is_prose(masked, start)
    ]


def _chip_or_catalog(sentence: str) -> bool:
    words = WORD_RE.findall(sentence)
    if len(words) <= 4:
        return True
    return bool(re.search(r"[—:]|,[^,]+,", sentence))


def _cohesion_findings(text: str, masked: str) -> list[Finding]:
    """A block must carry one thought: adjacent short sentences need a shared stem or a linker."""
    rule = Rule(
        "structure.block-cohesion",
        "машинный ритм",
        "",
        3.2,
        "В одном блоке соседние предложения не держат одну мысль: нет общих слов и связки. Так склеивают отдельные факты.",
        "Соберите блок вокруг одного действия. Следующая фраза должна опираться на предыдущую: повтор ключа, «эти», «поэтому», местоимение.",
        source="engine",
    )
    output: list[Finding] = []
    sentences = _sentences(masked)
    for block_start, block_end in _block_spans(text):
        inside = _prose_in_block(masked, sentences, block_start, block_end)
        if len(inside) < 2:
            continue
        for (left_start, left_end), (right_start, right_end) in zip(inside, inside[1:]):
            left = masked[left_start:left_end]
            right = masked[right_start:right_end]
            if NEWS_RE.search(left) or NEWS_RE.search(right):
                continue
            # Adjacent writer/producer credits have one concrete subject: the
            # creative team. Require complete named-credit grammar, not a topic
            # word anywhere in the block (unrelated catalogue dumps still flag).
            name = r"[А-ЯЁ][а-яё-]+(?:\s+[А-ЯЁ][а-яё-]+){1,2}"
            writer = re.compile(r"^\s*Сценарий\s+написал(?:а)?\s+" + name + r"\.\s*$")
            producers = re.compile(r"^\s*Среди\s+продюсеров(?:\s+проекта)?\s*[—–-]\s*" + name + r"(?:\s*(?:,|и)\s*" + name + r")*\.\s*$")
            if writer.fullmatch(left) and producers.fullmatch(right):
                continue
            if re.search(r"\d", left) or re.search(r"\d", right):
                continue
            left_n = len(WORD_RE.findall(left))
            right_n = len(WORD_RE.findall(right))
            if left_n > 14 or right_n > 14:
                continue
            if not (_chip_or_catalog(left) and _chip_or_catalog(right)):
                continue
            if left.rstrip().endswith("?"):
                continue
            if CONNECTOR_RE.search(right.strip()):
                continue
            if _content_stems(left) & _content_stems(right):
                continue
            output.append(_finding(text, left_start, right_end, rule))
    return output


def _answer_chip_findings(text: str, masked: str) -> list[Finding]:
    """«Да. Факт. Факт.» — обрубки ответа, а не связный абзац."""
    rule = Rule(
        "structure.answer-chips",
        "машинный ритм",
        "",
        3.0,
        "Блок начинается с «Да/Нет/Конечно» и сразу сыплет отдельные фразы. Это обрубки, а не ответ.",
        "Свяжите подтверждение с объяснением в одном предложении: «Можно: соло считает только твои дела».",
        source="engine",
    )
    output: list[Finding] = []
    sentences = _sentences(masked)
    chip = re.compile(r"^(?:да|нет|конечно)[.!?]*$", re.IGNORECASE)
    for block_start, block_end in _block_spans(text):
        inside = _prose_in_block(masked, sentences, block_start, block_end)
        if len(inside) < 2:
            continue
        first_start, first_end = inside[0]
        if chip.match(masked[first_start:first_end].strip()):
            output.append(_finding(text, first_start, inside[1][1], rule))
    return output


def _structural_findings(text: str, masked: str) -> list[Finding]:
    output: list[Finding] = []
    long_sentence_rule = Rule("structure.long-sentence", "машинный ритм", "", 2.0, "Предложение перегружено и скрывает несколько мыслей.", "Разделите в месте, где меняется причина, действие или вывод.", source="engine")
    sentences = _sentences(masked)
    prose = [(start, end) for start, end in sentences if _is_prose(masked, start)]
    for start, end in prose:
        if len(WORD_RE.findall(masked[start:end])) >= 42:
            output.append(_finding(text, start, end, long_sentence_rule))

    openers: dict[str, list[tuple[int, int, int]]] = {}
    normalized: list[tuple[int, int, tuple[str, ...]]] = []
    for number, (start, end) in enumerate(prose):
        tokens = list(WORD_RE.finditer(masked, start, end))
        words = tuple(token.group().lower().replace("ё", "е") for token in tokens)
        normalized.append((start, end, words))
        if len(words) < 7 or any(word.isdigit() for word in words[:3]) or masked[start:start + 1] in {'«', '"'}:
            continue
        opener = " ".join(words[:3])
        openers.setdefault(opener, []).append((number, tokens[0].start(), tokens[2].end()))
    for opener, positions in openers.items():
        for index in range(2, len(positions)):
            if positions[index][0] - positions[index - 2][0] <= 8:
                _, start, end = positions[index]
                repeat_rule = Rule("structure.repeated-opener", "машинный ритм", "", 1.8, f"Не менее трёх близких предложений начинаются с «{opener}». Повтор может быть намеренным; проверьте ритм.", "Сохраните повтор, если он нужен для сравнения; иначе разнообразьте начало.", source="engine")
                output.append(_finding(text, start, end, repeat_rule))

    for index, (start, end, words) in enumerate(normalized):
        if len(words) < 8:
            continue
        for previous_start, previous_end, previous_words in normalized[max(0, index - 8):index]:
            if len(previous_words) < 8:
                continue
            same_numbers = tuple(word for word in words if word.isdigit()) == tuple(
                word for word in previous_words if word.isdigit()
            )
            if words == previous_words or (same_numbers and min(len(words), len(previous_words)) >= 10 and difflib.SequenceMatcher(None, previous_words, words, autojunk=False).ratio() >= 0.90):
                line, _ = _line_column(text, previous_start)
                duplicate = Rule("structure.duplicate-sentence", "повтор содержания", "", 2.2, f"Предложение почти повторяет фразу из строки {line}: «{text[previous_start:previous_end][:160]}». Это редакторская подсказка, не доказательство авторства ИИ.", "Проверьте, добавляет ли повтор новый факт; при необходимости объедините фразы.", source="engine")
                output.append(_finding(text, start, end, duplicate))
                break

    # A short repeated credit is semantically redundant despite different labels.
    credits: dict[str, tuple[int, int, str | None]] = {}
    credit_pattern = re.compile(r"\b(?i:режисс[её]р|постановщик)\b(?:[ \t\w]|«[^»\n]{1,140}»|\"[^\"\n]{1,140}\"){0,80}[—:]\s*([А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+){1,2})")
    for match in credit_pattern.finditer(masked):
        if not _is_prose(masked, match.start()):
            continue
        name = match.group(1).lower().replace("ё", "е")
        title_match = re.search(r'«([^»]+)»|"([^"]+)"', match.group())
        title = next((value for value in title_match.groups() if value), None) if title_match else None
        title = title.lower().replace("ё", "е") if title else None
        previous = credits.get(name)
        if previous and match.start() - previous[1] <= 1800 and not (title and previous[2] and title != previous[2]):
            line, _ = _line_column(text, credits[name][0])
            duplicate = Rule("structure.duplicate-credit", "повтор содержания", "", 2.2, f"Тот же режиссёр уже назван в строке {line}. Проверьте, относится ли повтор к тому же фильму; это не доказательство авторства ИИ.", "Для одного фильма оставьте один кредит; для разных фильмов уточните названия.", source="engine")
            output.append(_finding(text, match.start(), match.end(), duplicate))
        credits[name] = (match.start(), match.end(), title)
    output.extend(_heading_findings(text))
    output.extend(_staccato_findings(text, masked))
    output.extend(_cohesion_findings(text, masked))
    output.extend(_answer_chip_findings(text, masked))
    output.extend(_clarity_findings(text, masked))
    output.extend(_quotation_findings(text, masked))
    return output


def _clarity_findings(text: str, masked: str) -> list[Finding]:
    """Catch swallowed clause members and terms a first-time reader cannot decode."""
    output: list[Finding] = []
    label_agent = Rule(
        "clarity.swallowed-subject",
        "пропуск членов",
        "",
        3.4,
        "Ярлык режима стоит на месте подлежащего. Читатель не понимает, кто действует: соло — это не человек.",
        "Вставьте проглоченное слово. Спросите: кто считает дела? Пример: «В режиме соло игра считает только ваши дела».",
        source="engine",
    )
    hanging_verb = Rule(
        "clarity.opaque-verb",
        "пропуск членов",
        "",
        3.4,
        "Глагол метафорический и без сцены. «Вешает призы» для нового читателя — крючок на стену, не настройка награды.",
        "Спросите: что родитель делает с призом? Замените точным глаголом: назначает, задаёт, указывает награду за медаль.",
        source="engine",
    )
    undefined_rank = Rule(
        "clarity.undefined-term",
        "непонятный термин",
        "",
        3.4,
        "Бронза, серебро и золото названы без слова «медаль» или «место». Новичок не знает, что это ступени награды, а не металл.",
        "Спросите: что получает человек? При первом упоминании напишите «медали бронзы, серебра и золота» или «за 1–3 место».",
        source="engine",
    )
    swallowed_pred = Rule(
        "clarity.swallowed-predicate",
        "пропуск членов",
        "",
        3.0,
        "После тире нет глагола: «родитель — застеленную кровать». Второй член предложения проглочен.",
        "Спросите: что делает родитель? Повторите глагол: «ребёнок видит героя, родитель видит застеленную кровать».",
        source="engine",
    )
    for match in re.finditer(
        r"(?:^|[.!?:]\s+)(?:можно[:\s]+)?(?P<sub>соло|пати|данж|квест)\s+"
        r"(?P<verb>считает|считают|открывает|даёт|дает|ведёт|ведет|играет)\b",
        masked,
        re.IGNORECASE | re.MULTILINE,
    ):
        if _is_prose(masked, match.start("sub")):
            output.append(_finding(text, match.start("sub"), match.end("verb"), label_agent))
    for match in re.finditer(r"\bвешает(?:ся)?\s+(?:приз\w*|наград\w*)", masked, re.IGNORECASE):
        if _is_prose(masked, match.start()):
            output.append(_finding(text, match.start(), match.end(), hanging_verb))
    for start, end in _sentences(masked):
        if not _is_prose(masked, start):
            continue
        sentence = masked[start:end]
        if (
            re.search(r"бронз", sentence, re.IGNORECASE)
            and re.search(r"серебр", sentence, re.IGNORECASE)
            and re.search(r"золот", sentence, re.IGNORECASE)
            and not re.search(r"медал|мест[аоу]|наградн", sentence, re.IGNORECASE)
        ):
            output.append(_finding(text, start, end, undefined_rank))
    for match in re.finditer(
        r"\b(?P<who>родитель|ребёнок|ребенок|игрок|взрослый|партнёр|партнер)\s+[—–]\s+"
        r"(?P<rest>[а-яё-]*(?:нн)?(?:ую|ая|ое|ый|ой|ые)\b)",
        masked,
        re.IGNORECASE,
    ):
        if _is_prose(masked, match.start()):
            output.append(_finding(text, match.start(), match.end(), swallowed_pred))
    return output


def _quotation_findings(text: str, masked: str) -> list[Finding]:
    """Flag decorative/unattributed prose, not all quoted entity names.

    Attribution is a textual cue, never proof that a quotation is authentic.
    Keep offsets against the original input, including Markdown/HTML.
    """
    output: list[Finding] = []
    quotation = re.compile(r'«([^»\n]{1,1000})»|“([^”\n]{1,1000})”|"([^"\n]{1,1000})"')
    attribution = re.compile(
        r"\b(?:сказал[аи]?|говорит|заявил[аи]?|рассказал[аи]?|написал[аи]?|"
        r"отметил[аи]?|объяснил[аи]?|сообщил[аи]?|подчеркнул[аи]?|уточнил[аи]?|добавил[аи]?|"
        r"по\s+словам|в\s+интервью|цитат[ауы]|источник)\b|https?://",
        re.IGNORECASE,
    )
    entity = re.compile(
        r"\b(?:фильм(?:[ауы]|ам|ов|ами|е|ом)?|картин(?:[ауы]|ам|ами)|сериал[ауы]?|книг[ауы]|роман[ауы]?|"
        r"песн[яию]|альбом[ауы]?|название|называется|проект[ауы]?|"
        r"спектакл[ьяю]|(?:статья|статьи))\s*[:—-]?\s*$", re.IGNORECASE,
    )
    for match in quotation.finditer(masked):
        inner = next(group for group in match.groups() if group is not None)
        words = WORD_RE.findall(inner)
        # Short quoted metaphors need attention even without a full sentence.
        decorative = re.search(
            r"\b(?:нов(?:ая|ой|ую)\s+глав(?:а|ой|у|ы)|втор(?:ая|ой|ую)\s+жизн(?:ь|и|ью)|"
            r"маги(?:я|и|ю|ей)\s+кино|идеальн(?:ый|ого|ым)\s+шторм(?:а|ом)?|"
            r"глот(?:ок|ком|ка)\s+свежего\s+воздуха|нов(?:ый|ого|ым)\s+уров(?:ень|ня|нем)|"
            r"поворотн(?:ый|ого|ым)\s+момент(?:а|ом)?|формул(?:а|ы|ой|у)\s+успеха|"
            r"тих(?:ая|ой|ую)\s+революци(?:я|и|ю|ей))\b", inner, re.IGNORECASE,
        )
        before = text[max(text.rfind('\n', 0, match.start()) + 1, match.start() - 180):match.start()]
        after = text[match.end():min(len(text), match.end() + 180)].split('\n')[0]
        before = re.split(r"[.!?]\s+", before)[-1]
        source_after = re.search(r"^[.!?]?\s*(?:источник|цитата)\s*:\s*https?://[^\s]+", after, re.IGNORECASE)
        after = source_after.group() if source_after else re.split(r"[.!?]\s+", after)[0]
        # Exclude other quotations from attribution windows to avoid a previous
        # quoted character saying "он сказал" legitimising the next quote.
        nearby = quotation.sub(' ', before + ' ' + after)
        illustrative = re.search(
            r"\b(?:пример(?:ы)?\s+(?:запроса|формулировки|реплики)|"
            r"можно\s+(?:сразу\s+)?(?:спросить|описать\s+(?:обстоятельства|задачу|пожелания)))\s*:\s*$",
            before, re.IGNORECASE,
        )
        speech_intro = bool(re.search(
            r"\b(?:говорит|сказал[аи]?|заявил[аи]?|кричит|отвечает|шепчет|ор[её]т)\s*[:,—]?\s*$",
            before,
            re.IGNORECASE,
        ))
        scenic_chip = (
            1 <= len(words) <= 4
            and not entity.search(before)
            and not illustrative
            and (speech_intro or inner[:1].islower())
        )
        # A literal work title may itself contain a stock metaphor. Protect
        # explicitly introduced titles before checking decorative wording.
        # The same words in unmarked prose must still receive a finding.
        title_list = re.search(
            r'\b(?:фильм(?:ам|ов|ы|ами)|картин(?:ам|ами|ы))\s+'
            r'(?:(?:«[^»\n]{1,140}»|“[^”\n]{1,140}”|"[^"\n]{1,140}")'
            r'(?:\s+(?:19|20)\d{2}\s+года)?\s*(?:,|и|а\s+также)\s*)+$',
            before, re.I)
        if entity.search(before) or title_list:
            continue
        if decorative:
            rule = Rule("quotation.decorative", "декоративные кавычки", "", 3.0,
                        "Кавычки выделяют шаблонную метафору без указанного автора. Это может быть авторский приём; проверьте необходимость.",
                        "Назовите конкретное изменение без кавычек и метафоры.", source="engine")
        elif scenic_chip:
            rule = Rule(
                "quotation.scenic-chip",
                "декоративные кавычки",
                "",
                3.2,
                "Короткая бытовая реплика в кавычках имитирует сцену. Модели так оживляют текст: «уберись», «молодец», хотя это не чужая речь и не название.",
                "Уберите кавычки и скажите прямо: велит убраться, похвала без дела не считается. Кавычки оставьте названию или полной цитате с говорящим и источником.",
                source="engine",
            )
        elif attribution.search(nearby) or entity.search(before) or illustrative:
            continue
        elif len(words) >= 5 and (len(words) >= 8 or re.search(r"[.!?]$|[!?]", inner) or re.search(r"\b(?:это|мы|я|вы|должен|важнее|сильнее)\b|[—:]", inner, re.IGNORECASE)):
            rule = Rule("quotation.unattributed-prose", "цитата без атрибуции", "", 3.0,
                        "Развёрнутая фраза оформлена как прямая речь; рядом не найден говорящий или источник. Проверка не устанавливает подлинность цитаты.",
                        "Для прямой речи укажите говорящего и первоисточник. Собственную мысль изложите без цитатного оформления.", source="engine")
        else:
            continue
        output.append(_finding(text, match.start(), match.end(), rule))
    # Markdown blocks are often legitimate extracts, so flag only complete
    # unattributed sentences, not title blocks or every line beginning with >.
    for match in re.finditer(r"(?m)^\s*>\s+[^\n]+", masked):
        line = match.group()
        if len(WORD_RE.findall(line)) < 6 or not re.search(r"[.!?]", line):
            continue
        start_line = text.rfind('\n', 0, max(0, match.start() - 1)) + 1
        window = text[max(0, start_line - 180):match.start()] + text[match.end():match.end() + 180]
        if attribution.search(window):
            continue
        rule = Rule("quotation.unattributed-block", "цитата без атрибуции", "", 2.0,
                    "Цитатный блок не сопровождается явной атрибуцией. Это также может быть пример или выдержка из документа.",
                    "Укажите, чьи это слова; собственный текст оформите обычным абзацем. Пример явно подпишите.", source="engine")
        if re.search(r"\b(?:пример|образец|вариант|фрагмент|выдержка)\b", window, re.IGNORECASE):
            continue
        output.append(_finding(text, match.start(), match.end(), rule))
    return output


def _release_date_repetition_findings(text: str, masked: str) -> list[Finding]:
    """Conservative adjacent date-only release restatement, never date counting."""
    rule = Rule("editorial.repeated-release-date", "editorial-padding", "", 3.0,
                "Соседнее предложение повторяет ту же полную дату премьеры другим обозначением релиза.",
                "Оставьте дату один раз; сохраните отдельное предложение, если оно сообщает другой рынок, время или событие.", source="engine")
    months = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    date_only = re.compile(
        r"^\s*(?P<label>премьера\s+(?:назначена|запланирована)\s+на|дата\s+(?:релиза|премьеры)\s*[:—–-])\s*"
        r"(?P<day>0?[1-9]|[12]\d|3[01])\s+(?P<month>" + "|".join(months) +
        r")\s+(?P<year>(?:19|20)\d{2})(?:\s+года?)?\s*[.!]?\s*$", re.I)
    output = []
    sentences = list(_sentences(masked))
    for (a, b), (c, d) in zip(sentences, sentences[1:]):
        first, second = date_only.fullmatch(masked[a:b]), date_only.fullmatch(masked[c:d])
        if not first or not second or not _is_prose(masked, a) or not _is_prose(masked, c):
            continue
        # Different paragraphs, list rows, quotes and attribution are intentionally
        # outside this narrow rule. Markets/times/entities cannot fit date_only.
        if "\n" in masked[a:d] or re.search(r'[«»“”"]|^\s*[>*•-]', text[a:d]):
            continue
        if first.group("label").casefold() == second.group("label").casefold():
            continue
        one = (int(first.group("day")), first.group("month").casefold(), int(first.group("year")))
        two = (int(second.group("day")), second.group("month").casefold(), int(second.group("year")))
        if one == two:
            start = c + len(masked[c:d]) - len(masked[c:d].lstrip())
            output.append(_finding(text, start, d, rule))
    return output


def _deduplicate(findings: Iterable[Finding]) -> list[Finding]:
    kept: list[Finding] = []
    for candidate in sorted(findings, key=lambda item: (-item.weight, item.start, item.end)):
        if any(candidate.id == existing.id and candidate.start == existing.start and candidate.end == existing.end for existing in kept):
            continue
        kept.append(candidate)
    return sorted(kept, key=lambda item: (item.start, item.end, -item.weight))


def _label(score: int, language: str = "ru") -> str:
    if language == "en":
        if score < 15:
            return "low editorial style risk"
        if score < 35:
            return "some stock phrasing"
        if score < 60:
            return "noticeably formulaic text"
        return "high density of stock phrasing"
    if score < 15:
        return "низкий риск"
    if score < 35:
        return "отдельные штампы"
    if score < 60:
        return "заметно шаблонный текст"
    return "высокая плотность нейроклише"


_STAGED_REVERSAL_RULE = Rule(
    "publication.staged-reversal", "редакторская связность", "", 3.0,
    "После общего «казалось, что подходит» фраза «когда дошло» обещает поворот, "
    "но итог остаётся таким же общим: не названо, что именно помешало.",
    "Если препятствие уже названо, уберите повтор. Иначе сообщите, что обнаружилось при проверке.",
    source="engine",
)
_VAGUE_STUDY_BRIDGE_RULE = Rule(
    "publication.vague-study-bridge", "редакторская связность", "", 2.4,
    "Подводка к исследованию отсылает к знакомым или похожим примерам, "
    "хотя предыдущий абзац их так не называл. Читателю нужно самому догадаться, что сравнивают.",
    "Назовите наблюдение, которое связывает абзацы, и уточните, что именно показало исследование.",
    source="engine",
)
_REVERSAL_SETUP = re.compile(
    r"пока\b[^,\n]{1,100},\s+(?:вс[её]|каждый|каждая|каждое|(?:все\s+)?варианты)\s+"
    r"(?:выглядел(?:а|о|и)?|казал(?:ся|ась|ось|ись))\s+(?:вполне\s+)?"
    r"(?:подходящ\w*|удачн\w*|убедительн\w*|идеальн\w*|многообещающ\w*)", re.I)
_REVERSAL_OUTCOME = re.compile(
    r"когда\s+дошло\s+до\s+[\w -]{1,75},\s+(?:"
    r"(?:выбирать|смотреть|включать|использовать|запускать|показывать|применять)\s+(?:оказалось\s+)?нечего|"
    r"(?:оказалось,\s+что\s+)?(?:ничего|ни один вариант)\s+не\s+подош(?:ло|[её]л))", re.I)
_STUDY_BRIDGE = re.compile(
    r"^(?:знакомые|похожие|схожие|те\s+же)\s+"
    r"(?P<referent>названия|случаи|истории|ответы|примеры|ситуации)\s+"
    r"(?:всплывали|встречались|появлялись|попадались)\s+и\s+в\s+"
    r"(?:исследовании|эксперименте|опросе)\b", re.I)
_QUOTED_PUBLICATION_TEXT = re.compile(
    r'«[^»]*»|“[^”]*”|"[^"\n]*"|<blockquote\b[^>]*>.*?</blockquote>|^[ \t]*>[^\n]*',
    re.I | re.M | re.S,
)


def _publication_narrative_findings(
    text: str, masked: str, sentences: list[tuple[int, int]],
) -> list[Finding]:
    """Two bounded copydesk cues over adjacent prose, not a semantic coherence score."""
    output = []
    quotations = [(m.start(), m.end()) for m in _QUOTED_PUBLICATION_TEXT.finditer(text)]

    def quoted(start: int, end: int) -> bool:
        return any(left < end and start < right for left, right in quotations)

    previous: tuple[int, int] | None = None
    for block_start, block_end in _block_spans(text, include_article_container=False):
        inside = _prose_in_block(masked, sentences, block_start, block_end)
        if not inside:
            previous = None
            continue
        for (start, middle), (next_start, end) in zip(inside, inside[1:]):
            if (_REVERSAL_SETUP.fullmatch(masked[start:middle].rstrip(".!? \t"))
                    and _REVERSAL_OUTCOME.fullmatch(masked[next_start:end].rstrip(".!? \t"))
                    and not quoted(start, end)):
                output.append(_finding(text, start, end, _STAGED_REVERSAL_RULE))
        start, end = inside[0]
        bridge = _STUDY_BRIDGE.match(masked[start:end])
        if bridge and previous and len(inside) >= 2:
            left, right = previous
            # The earlier block can establish the referent by name or quote.
            # Keep legitimate continuity and let an editor judge other cases.
            referent = bridge.group("referent").casefold()[:-1]
            prior_words = WORD_RE.findall(masked[left:right].casefold())
            if (not any(word.startswith(referent) for word in prior_words)
                    and not re.search(r"<h[1-6]\b", text[right:start], re.I)
                    and not quoted(left, right)
                    and not quoted(start, end)):
                output.append(_finding(text, start, end, _VAGUE_STUDY_BRIDGE_RULE))
        previous = (inside[0][0], inside[-1][1])
    return output


def _publication_findings(text: str, masked: str, *, narrative: bool = True) -> list[Finding]:
    """Conservative copydesk cues, not semantic proof or an AI detector.

    A quotation or a brief is not a long-form article. Topic families below
    identify a narrow observable jump; they do not infer narrative meaning.
    """
    output: list[Finding] = []
    sentences = _sentences(masked)
    if narrative:
        output.extend(_publication_narrative_findings(text, masked, sentences))
    # Copy-desk instructions accidentally left in reader-facing prose. Match
    # the editorial clause only: adjacent attributed claims remain intact.
    editorial_aside = re.compile(
        r"\b(?:формулировка\s+оставляет\s+место\s+художественной\s+реконструкции|"
        r"экранную\s+историю\b[^.!?;:\n]{0,100}?\s+следует\s+отделять\b[^.!?;:\n]{0,100}|"
        r"пересказ\s+(?:таких\s+)?обвинений\s+требует\s+сохранения\s+авторства|"
        r"дальнейшие\s+сведения\b[^.!?;\n]{0,100}?\s+требуют\s+отдельных\s+источников)\b", re.I)
    aside_rule = Rule("publication.editorial-aside", "AISPLAINING", "", 3.0,
                      "В читательский текст попала инструкция редактору: как отделять экранный сюжет от документов, пересказывать обвинения или искать источники. Проверьте, сообщает ли этот фрагмент конкретный факт.",
                      "Удалите редакционную оговорку. Сохраните прямую атрибуцию спорного утверждения, конкретные различия с документами и полезные сведения о доступности; не превращайте неподтверждённое в факт.", source="engine")
    for start, end in _block_spans(text):
        if re.search(r"(?im)^\s*>|<blockquote\b", text[max(0, start - 20):end]):
            continue
        for match in editorial_aside.finditer(masked, start, end):
            end = match.end() - (len(match.group()) - len(match.group().rstrip()))
            output.append(_finding(text, match.start(), end, aside_rule))
    production = re.compile(r"\b(?:снимал\w*|съ[её]м\w*|площадк\w*|локаци\w*)\b", re.I)
    music = re.compile(r"\b(?:музык\w*|оркестр\w*|саундтрек\w*|композитор\w*)\b", re.I)
    transition = re.compile(r"\b(?:звуч\w*|звук\w*|музыкальн\w*\s+оформлен\w*|"
                            r"съ[её]м\w*\s+и\s+(?:музык\w*|звук\w*)|"
                            r"отдельно\s+(?:о\s+)?(?:музык\w*|саундтрек\w*))\b", re.I)
    # Several unrelated metadata families in a *long-form* paragraph are an
    # observable fact-inventory cue. Lexical overlap/anaphora suppresses it;
    # this is intentionally not a general semantic coherence classifier.
    families = [
        production, music,
        re.compile(r"\b(?:режисс[её]р\w*|постановщик\w*|акт[её]р\w*|главн\w*\s+рол\w*)\b", re.I),
        re.compile(r"\b(?:возрастн\w*\s+маркировк\w*|хронометраж\w*|длительност\w*)\b", re.I),
        re.compile(r"\b(?:бюджет\w*|кассов\w*\s+сбор\w*)\b", re.I),
    ]
    for block_start, block_end in _block_spans(text):
        if re.search(r"(?im)^\s*>|<blockquote\b", text[max(0, block_start - 20):block_end]):
            continue
        inside = _prose_in_block(masked, sentences, block_start, block_end)
        if len(inside) < 3:
            continue
        values = [masked[a:b] for a, b in inside]
        topic_sets = [{number for number, family in enumerate(families) if family.search(value)} for value in values]
        if (len(WORD_RE.findall(masked)) >= 120
                and len(set.union(*topic_sets)) >= 3
                and all(len(topic) == 1 for topic in topic_sets)
                and sum(not (_content_stems(left) & _content_stems(right))
                        and not CONNECTOR_RE.search(right.strip())
                        for left, right in zip(values, values[1:])) >= 2):
            rule = Rule("publication.fact-inventory", "редакторская связность", "", 1.8,
                        "Один абзац перечисляет не менее трёх разных производственных характеристик; соседние фразы не имеют найденного лексического или местоименного продолжения. Это ограниченный структурный сигнал, не доказательство отсутствия смысловой связи.",
                        "Выберите вопрос, на который отвечает абзац. Остальные факты распределите по подходящим разделам; значимость раскрывайте проверенным контекстом. Не вставляйте союзы ради прохождения проверки.", source="engine")
            output.append(_finding(text, inside[0][0], inside[-1][1], rule))
        for index in range(2, len(inside)):
            previous = [masked[a:b] for a, b in inside[:index]]
            start, end = inside[index]
            current = masked[start:end]
            if (sum(bool(production.search(value)) for value in previous) >= 2
                    and music.search(current)
                    and not music.search(" ".join(previous))
                    and not transition.search(current)
                    and not production.search(current)):
                rule = Rule("publication.production-topic-jump", "редакторская связность", "", 2.4,
                            "Абзац о местах съёмок внезапно переходит к музыке. Найдены две разные темы без выраженного перехода; это подсказка редактору, не оценка истинности фактов.",
                            "Разделите географию съёмок и музыку на тематические абзацы. Раскройте значимость каждой детали по источнику; не добавляйте выдуманную причинность или механическое «поэтому».", source="engine")
                output.append(_finding(text, start, end, rule))
    prose = [(a, b) for a, b in sentences if _is_prose(masked, a)]
    prose_words = sum(len(WORD_RE.findall(masked[a:b])) for a, b in prose)
    subheads = bool(re.search(r"(?m)^#{2,6}[ \t]+\S|(?is:<h[2-6]\b)", text))
    # A complete long-form input must be opted into publication mode. Never
    # demand headings from a news flash, UI snippet or one quoted paragraph.
    if prose_words >= 160 and len(prose) >= 8 and not subheads:
        first = prose[0]
        rule = Rule("publication.section-navigation", "структура статьи", "", 1.2,
                    "В развёрнутом материале нет подзаголовков. Это проверка навигации, а не требование Google или доказательство плохого текста.",
                    "Разделите разные читательские вопросы подзаголовками: свежий повод, герой и роль, подтверждённый исторический контекст, создание фильма и доступность. Оставляйте только разделы с новой полезной информацией.", source="engine")
        output.append(_finding(text, first[0], first[1], rule))
    return output


def analyze_text(text: str | None = None, source: str = "<text>", rules: Sequence[Rule] | None = None, *, kind: str = "article", document: dict | None = None, language: str = "auto") -> Report:
    structure = None
    if document is not None:
        if text is not None:
            raise ValueError("submit text or document, not both")
        from .structured import normalize_document, analysis_mask
        text, structure = normalize_document(document)
        masked = _mask_ignored(analysis_mask(text, structure))
    else:
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        masked = _mask_ignored(text)
    language = resolve_language(masked, language)
    if language == "en":
        from .english_style import mask_english_quotations, editorial_findings, supported_marketing_claim
        masked = mask_english_quotations(masked)
    active_rules = tuple(rule for rule in (rules or load_rules(language=language)) if rule.enabled)
    findings: list[Finding] = []
    for rule in active_rules:
        pattern = re.compile(rule.pattern, re.IGNORECASE | re.DOTALL)
        for match in pattern.finditer(masked):
            if language == "en" and rule.id in {"en.marketing-claim", "en.paired-adjectives"}:
                sentence = next((masked[a:b] for a, b in _sentences(masked) if a <= match.start() < b), "")
                if supported_marketing_claim(sentence):
                    continue
            if rule.id in {"editorial_plot_narrates_intro", "editorial_plot_upended_life", "editorial_iconic_toys_copula", "editorial_plot_adventure_wrapper"}:
                quotes = re.finditer(r'«[^»\n]*»|“[^”\n]*”|"[^"\n]*"', masked)
                if any(q.start() <= match.start() < q.end() for q in quotes):
                    continue
                sentence = next((masked[a:b] for a, b in _sentences(masked) if a <= match.start() < b), "")
                if re.search(r"\b(?:фраз[ауы]|выражени[ея]|оборот|клише|штамп|формулировк[аиу])\b", sentence, re.I):
                    continue
                block = next((masked[a:b] for a, b in _block_spans(text) if a <= match.start() < b), "")
                synopsis = re.search(r"\bсюжет\s+фильма\s+[«\"“]", block, re.I)
                if rule.id == "editorial_plot_narrates_intro" and match.group().casefold().startswith("история") and not synopsis:
                    continue
                if rule.id in {"editorial_plot_upended_life", "editorial_plot_adventure_wrapper"}:
                    promo = re.search(r"\bэто\s+остросюжетное,\s+полное\s+приключений\s+путешествие\s+по\s+миру\b", block, re.I)
                    if rule.id == "editorial_plot_adventure_wrapper" and not synopsis:
                        continue
                    if rule.id == "editorial_plot_upended_life" and not (re.search(r"\bсюжет\s+рассказывает\s+о\b", sentence, re.I) or (synopsis and re.search(r"\bистория\s+рассказывает\s+о\b", sentence, re.I)) or (synopsis and promo)):
                        continue
            if rule.id == "editorial_director_synopsis_wrapper":
                quotes = re.finditer(r'«[^»\n]*»|“[^”\n]*”|"[^"\n]*"', masked)
                if any(q.start() <= match.start() < q.end() for q in quotes):
                    continue
            if rule.id == "editorial_measurable_result":
                sentence = next((masked[start:end] for start, end in _sentences(masked) if start <= match.start() < end), "")
                if re.search(r"\d+(?:[.,]\d+)?\s*(?:%|процент|секунд|минут|час|руб|₽)\b|\d+\s*%|(?:вырос|снизил|увеличил|сократил|составил)\w*[^.!?]{0,35}\d+(?:[.,]\d+)?", sentence, re.IGNORECASE):
                    continue
            if rule.id.endswith("vague-source"):
                nearby = text[max(0, match.start() - 160):min(len(text), match.end() + 160)]
                if re.search(r"https?://|\[[0-9]+\]|\b(?:19|20)\d{2}\b|\b\d+(?:[.,]\d+)?\s*%", nearby):
                    continue
            findings.append(_finding(text, match.start(), match.end(), rule))
    structural_text = analysis_mask(text, structure) if structure is not None else text
    if language == "en":
        findings.extend(editorial_findings(text, masked, structure, kind=kind))
    else:
        findings.extend(_structural_findings(structural_text, masked))
        findings.extend(_release_date_repetition_findings(text, masked))
    if structure is not None and language == "ru":
        from .structured import redundant_ui_blocks, explanatory_headings
        rule = Rule("structure.ui-aisplaining", "AISPLAINING", "", 4.0,
                    "Текст повторяет действия, уже названные полями и кнопкой этой формы, без полезных условий или новой информации.",
                    "Удалите повторяющий вводный текст; сохраните конкретные ограничения, сроки, ошибки и существенные условия.", source="engine")
        findings.extend(_finding(text, b["start"], b["end"], rule) for b in redundant_ui_blocks(structure))
        heading_rule = Rule("structure.heading-aisplaining", "AISPLAINING", "", 2.5,
                            "Заголовок обещает объяснение простыми словами или по шагам вместо названия предмета раздела.",
                            "Назовите тему или конкретный вопрос раздела. Полезное объяснение оставьте в основном тексте.", source="engine")
        findings.extend(_finding(text, b["start"], b["end"], heading_rule) for b in explanatory_headings(structure))
    findings = _deduplicate(findings)
    from .landing_brief import build_briefing, parse_kind

    kind = parse_kind(kind)
    if kind == "publication" and language == "ru":
        narrative = structure is None or structure["context"].get("surface") != "ui"
        findings = _deduplicate([*findings, *_publication_findings(text, masked, narrative=narrative)])
    if kind in {"landing", "presentation"} and language == "ru":
        from .presentation import presentation_candidates
        for candidate in presentation_candidates(text, masked, structure):
            rule = Rule(candidate["id"], "клиентская подача", "", candidate["weight"],
                        candidate["explanation"], candidate["suggestion"], source="engine")
            findings.append(_finding(text, candidate["start"], candidate["end"], rule))
        findings = _deduplicate(findings)
    if structure is not None:
        located = []
        for finding in findings:
            for block in structure["blocks"]:
                if finding.start >= block["end"] or finding.end <= block["start"] or block["role"] in {"label", "button"}:
                    continue
                start, end = max(finding.start, block["start"]), min(finding.end, block["end"])
                line, column = _line_column(text, start)
                located.append(dataclasses.replace(finding, start=start, end=end, line=line, column=column,
                               fragment=text[start:end], block_id=block["id"], role=block["role"],
                               block_start=start-block["start"], block_end=end-block["start"]))
        findings = located
        findings = _deduplicate(findings)
    briefing = build_briefing(text, kind) if language == "ru" and kind in {"landing", "presentation"} else None

    metric_mask = masked
    if structure is not None:
        metric_chars = list(masked)
        for block in structure["blocks"]:
            if block["role"] in {"title", "subheading"}:
                for index in range(block["start"] - (2 if block["role"] == "title" else 3), block["start"]):
                    metric_chars[index] = " "
        metric_mask = "".join(metric_chars)
    analyzed_characters = 0
    weighted_characters = 0.0
    for start, end in _sentences(masked):
        meaningful = len(re.sub(r"\s+", "", metric_mask[start:end]))
        points = sum(finding.weight for finding in findings if finding.start < end and finding.end > start)
        risk = 1.0 - math.exp(-points / 6.0)
        analyzed_characters += meaningful
        weighted_characters += meaningful * risk
    risk_percent = round(100 * weighted_characters / max(1, analyzed_characters))

    covered = [False] * len(text)
    for finding in findings:
        for index in range(finding.start, min(len(text), finding.end)):
            if not text[index].isspace():
                covered[index] = True
    content_characters = sum(1 for character in metric_mask if not character.isspace())
    coverage_percent = round(100 * sum(covered) / max(1, content_characters))
    category_scores: dict[str, float] = {}
    for finding in findings:
        category_scores[finding.category] = round(category_scores.get(finding.category, 0.0) + finding.weight, 1)
    return Report(
        source=source,
        risk_percent=max(0, min(100, risk_percent)),
        coverage_percent=max(0, min(100, coverage_percent)),
        label=_label(risk_percent, language),
        language=language,
        disclaimer=("An editorial risk index for formulaic style, not a probability of AI authorship."
                    if language == "en" else "Это индекс риска шаблонного стиля, а не вероятность авторства ИИ."),
        analyzed_words=len(WORD_RE.findall(masked)),
        analyzed_characters=analyzed_characters,
        findings=tuple(findings),
        category_scores=dict(sorted(category_scores.items(), key=lambda item: (-item[1], item[0]))),
        kind=kind,
        stranger_briefing=briefing,
        structure=structure,
    )


def discover_paths(values: Sequence[str]) -> list[Path]:
    output: list[Path] = []
    for raw in values:
        path = Path(raw)
        if path.is_dir():
            output.extend(sorted(value for value in path.rglob("*") if value.suffix.lower() in SUPPORTED_SUFFIXES))
        elif path.is_file():
            output.append(path)
        else:
            raise FileNotFoundError(raw)
    return list(dict.fromkeys(output))
