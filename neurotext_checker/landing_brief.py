"""Stranger-comprehension briefing for landings and presentations.

This is a separate flow from neuroslop density. It answers one question in
plain Russian: would a person who does not know the system understand what
is happening. The verdict is assembled from deterministic gaps, not from a
model, so tests can pin exact answers.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Iterable

ALLOWED_KINDS = ("article", "publication", "case_study", "landing", "presentation")
QUESTION = "Поймёт ли незнакомый с системой человек, о чём тут?"

ROLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("родитель", re.compile(r"\bродител\w*", re.IGNORECASE)),
    ("ребёнок", re.compile(r"\b(?:ребён\w*|ребен\w*|малыш\w*)", re.IGNORECASE)),
    ("учитель", re.compile(r"\b(?:учител\w*|преподаватель\w*)", re.IGNORECASE)),
    ("ученик", re.compile(r"\b(?:ученик\w*|студент\w*)", re.IGNORECASE)),
    ("врач", re.compile(r"\b(?:врач\w*|доктор\w*)", re.IGNORECASE)),
    ("пациент", re.compile(r"\bпациент\w*", re.IGNORECASE)),
    ("клиент", re.compile(r"\b(?:клиент\w*|покупател\w*)", re.IGNORECASE)),
)

INSTALL_RE = re.compile(
    r"ставить[^.!?\n]{0,48}не\s+нужн\w*|не\s+нужн\w*[^.!?\n]{0,48}ставить|без\s+установки",
    re.IGNORECASE,
)
WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+(?:-[A-Za-zА-Яа-яЁё0-9]+)*")
LOCATOR_RE = re.compile(
    r"\b(?:игр\w*|герой\w*|героя|герое|экран\w*|виртуал\w*|пиксел\w*|персонаж\w*)",
    re.IGNORECASE,
)

OPAQUE_HEADINGS: tuple[tuple[re.Pattern[str], str, str, str], ...] = (
    (
        re.compile(r"комнат\w*.{0,24}раст|раст\w*.{0,24}комнат", re.IGNORECASE),
        "Заголовок про комнату, которая растёт. Без «в игре» или «у героя» это читается как квартира, а не как награда в игре.",
        "Напишите, чья это комната и где она: «в игре у героя появляется своя комната».",
        "nearby",
    ),
    (
        re.compile(r"банк[аиуе].{0,20}раст|раст\w*.{0,20}банк", re.IGNORECASE),
        "Заголовок про банку, которая растёт. Новичок не знает, что это копилка очков в игре, а не банка на кухне.",
        "Скажите, что за банку и из чего она складывается, обычными словами.",
        "nearby",
    ),
    (
        re.compile(r"класс на выбор", re.IGNORECASE),
        "«Класс на выбор» для незнакомого человека — школьный класс, не герой в игре.",
        "Напишите «ребёнок выбирает героя» и назовите персонажей.",
        "heading",
    ),
    (
        re.compile(r"^\s*пати\s*$", re.IGNORECASE),
        "Заголовок «Пати» — внутренний жаргон. Новичок не знает, что это отряд героев.",
        "Назовите, кто появляется на экране: герои, персонажи, отряд.",
        "heading",
    ),
)


@dataclasses.dataclass(frozen=True)
class Heading:
    start: int
    end: int
    level: int
    text: str


@dataclasses.dataclass(frozen=True)
class BriefingGap:
    id: str
    start: int
    end: int
    fragment: str
    explanation: str
    suggestion: str
    answer_sentence: str

    def as_dict(self) -> dict[str, object]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class StrangerBriefing:
    kind: str
    question: str
    verdict: str
    answer: str
    gaps: tuple[BriefingGap, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "question": self.question,
            "verdict": self.verdict,
            "answer": self.answer,
            "gaps": [gap.as_dict() for gap in self.gaps],
        }


def parse_kind(value: object | None) -> str:
    if value is None:
        return "article"
    if not isinstance(value, str):
        raise ValueError("kind must be a string")
    kind = value.strip().lower()
    if kind not in ALLOWED_KINDS:
        raise ValueError("kind must be article, publication, case_study, landing, or presentation")
    return kind


def _plain(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _iter_headings(text: str) -> list[Heading]:
    found: list[Heading] = []
    for match in re.finditer(r"(?m)^(#{1,6})[ \t]+(.+?)[ \t]*$", text):
        found.append(Heading(match.start(), match.end(), len(match.group(1)), _plain(match.group(2))))
    for match in re.finditer(r"(?is)<h([1-6])\b[^>]*>(.*?)</h\1>", text):
        found.append(Heading(match.start(), match.end(), int(match.group(1)), _plain(match.group(2))))
    found.sort(key=lambda item: (item.start, item.end))
    return found


def _first_screen_end(text: str, headings: list[Heading]) -> int:
    if not headings:
        breaks = [match.start() for match in re.finditer(r"(?m)^---\s*$", text)]
        return breaks[0] if breaks else len(text)
    first = headings[0]
    if first.level == 1 and len(headings) > 1:
        return headings[1].start
    if first.level == 1:
        return len(text)
    return first.start


def _roles_in(text: str) -> set[str]:
    return {name for name, pattern in ROLE_PATTERNS if pattern.search(text)}


def _fragment(text: str, start: int, end: int) -> str:
    return re.sub(r"\s+", " ", text[start:end]).strip()


def _place(kind: str) -> str:
    return "с первого слайда" if kind == "presentation" else "с первого экрана"


def _on_first(kind: str) -> str:
    return "на первом слайде" if kind == "presentation" else "на первом экране"


def _roles_gap(text: str, first: str, first_end: int, kind: str) -> BriefingGap | None:
    later = _roles_in(text[first_end:])
    here = _roles_in(first)
    missing = later - here
    if len(later | here) < 2 or not missing:
        return None
    named = " и ".join(sorted(missing))
    return BriefingGap(
        id="briefing.roles-late",
        start=0,
        end=max(1, first_end),
        fragment=_fragment(text, 0, first_end)[:180],
        explanation=f"Дальше по тексту есть {named}, а {_on_first(kind)} этих ролей нет. Новичок не понимает, кто действует.",
        suggestion="На первом экране назовите, кто составляет список или задание и кто получает результат.",
        answer_sentence=(
            f"{_on_first(kind).capitalize()} не сказано, кто действует: дальше появляются {named}, "
            "а открывающий блок об этом молчит."
        ),
    )


def _install_gap(text: str, first_end: int) -> BriefingGap | None:
    hits = [match for match in INSTALL_RE.finditer(text) if match.start() < first_end]
    if len(hits) < 2:
        return None
    start, end = hits[0].start(), hits[-1].end()
    return BriefingGap(
        id="briefing.duplicate-claim",
        start=start,
        end=end,
        fragment=_fragment(text, start, end)[:180],
        explanation="На первом экране дважды сказано, что ставить приложение не нужно, разными словами. Это повтор, не новое знание.",
        suggestion="Оставьте установку один раз. На первом экране лучше сказать, кто играет и что получает.",
        answer_sentence="На первом экране дважды повторяется, что ставить приложение не нужно, хотя это уже было сказано.",
    )


def _thin_gap(text: str, first_end: int, kind: str) -> BriefingGap | None:
    words = WORD_RE.findall(text[:first_end])
    if len(words) >= 12:
        return None
    return BriefingGap(
        id="briefing.thin-first-screen",
        start=0,
        end=max(1, first_end),
        fragment=_fragment(text, 0, first_end)[:180] or text[:80],
        explanation=f"{_on_first(kind).capitalize()} слишком мало текста, чтобы понять, что это за продукт и зачем он.",
        suggestion="Напишите обычными словами: кто действует, что делает, что получает.",
        answer_sentence=f"{_on_first(kind).capitalize()} почти нет текста: незнакомый человек не успевает понять, что здесь происходит.",
    )


def _body_after(text: str, heading: Heading, headings: list[Heading]) -> str:
    following = [item.start for item in headings if item.start > heading.start]
    end = following[0] if following else len(text)
    return text[heading.end:end]


def _opaque_gaps(text: str, headings: list[Heading]) -> list[BriefingGap]:
    output: list[BriefingGap] = []
    for heading in headings:
        body = _body_after(text, heading, headings)[:420]
        nearby = f"{heading.text} {body}"
        for pattern, explanation, suggestion, scope in OPAQUE_HEADINGS:
            if not pattern.search(heading.text):
                continue
            haystack = heading.text if scope == "heading" else nearby
            if LOCATOR_RE.search(haystack):
                continue
            output.append(
                BriefingGap(
                    id="briefing.opaque-heading",
                    start=heading.start,
                    end=heading.end,
                    fragment=heading.text,
                    explanation=explanation,
                    suggestion=suggestion,
                    answer_sentence=explanation,
                )
            )
            break
    return output


def _verdict(gaps: Iterable[BriefingGap]) -> str:
    ids = {gap.id for gap in gaps}
    if not ids:
        return "да"
    if ids <= {"briefing.duplicate-claim"}:
        return "слабо"
    return "нет"


def _answer(kind: str, verdict: str, gaps: tuple[BriefingGap, ...]) -> str:
    if verdict == "да":
        where = _place(kind)
        return (
            f"Да. {where.capitalize()} видно, кто действует, что делает и что получает. "
            "Заголовки не требуют заранее знать устройство системы."
        )
    opener = {"нет": "Нет.", "слабо": "Слабо."}[verdict]
    sentences = [gap.answer_sentence.rstrip(".") + "." for gap in gaps]
    return " ".join([opener, *sentences])


def build_briefing(text: str, kind: str) -> StrangerBriefing:
    kind = parse_kind(kind)
    if kind == "article":
        raise ValueError("briefing is only for landing and presentation")
    headings = _iter_headings(text)
    first_end = _first_screen_end(text, headings)
    first = text[:first_end]
    gaps: list[BriefingGap] = []
    thin = _thin_gap(text, first_end, kind)
    if thin:
        gaps.append(thin)
    roles = _roles_gap(text, first, first_end, kind)
    if roles:
        gaps.append(roles)
    gaps.extend(_opaque_gaps(text, headings))
    install = _install_gap(text, first_end)
    if install:
        gaps.append(install)
    verdict = _verdict(gaps)
    return StrangerBriefing(
        kind=kind,
        question=QUESTION,
        verdict=verdict,
        answer=_answer(kind, verdict, tuple(gaps)),
        gaps=tuple(gaps),
    )
