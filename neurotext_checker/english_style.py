"""English editorial checks with source-preserving offsets and narrow contexts."""
from __future__ import annotations

import re

from .engine import Rule, _finding, _is_prose, _sentences


_QUOTES = re.compile(r'«[^»\n]*»|“[^”\n]*”|"[^"\n]*"|(?<!\w)‘[^’\n]*’(?!\w)|(?<!\w)\'[^\'\n]+\'(?!\w)|(?m:^\s*>[^\n]*)')


def mask_english_quotations(text: str) -> str:
    """Editorial examples and quoted speech do not count as the author's style."""
    chars = list(text)
    for match in _QUOTES.finditer(text):
        for index in range(match.start(), match.end()):
            if chars[index] != "\n":
                chars[index] = " "
    return "".join(chars)


_CADENCE = Rule(
    "en.structure.repetitive-cadence", "repetitive rhetoric", "", 3.0,
    "Three or more consecutive short slogans repeat the same opening or comparative rhythm. The form can obscure what actually changed.",
    "Combine the fragments and specify the feature, measured result or action.", source="engine",
)
_UI = Rule(
    "en.structure.ui-aisplaining", "redundant explanation", "", 4.0,
    "This instruction repeats the action already named by the control in the same UI form.",
    "Remove the instruction or use the space for a prerequisite, limit, deadline or error recovery.", source="engine",
)
_HEADING = Rule(
    "en.structure.heading-aisplaining", "redundant explanation", "", 2.5,
    "This heading advertises the explanation instead of identifying the subject.",
    "Name the topic or the question the section answers.", source="engine",
)


_INTERNAL_QA = Rule(
    "en.presentation.internal-qa", "reader relevance", "", 3.5,
    "The copy reports an internal verification result without explaining its value to the audience.",
    "Replace it with the product capability or example the audience can assess. Keep the verification record in technical documentation.", source="engine",
)


def conditional_rule_catalog() -> list[dict]:
    return [
        {**rule.as_dict(), "source": rule.source, "mutable": False, "automatic_edit": "review",
         "kinds": ["article", "publication", "landing", "presentation"]}
        for rule in (_CADENCE, _UI, _HEADING)
    ] + [{**_INTERNAL_QA.as_dict(), "source": _INTERNAL_QA.source, "mutable": False,
          "automatic_edit": "review", "kinds": ["landing", "presentation"]}]


_WORD = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")
_PARALLEL = {"no", "more", "less", "better", "faster", "smarter", "simpler", "stronger"}
_COMPARATIVE = re.compile(r"^(?:better|faster|smarter|simpler|stronger|easier|safer|cleaner)$", re.I)


def _cadence_findings(text: str, masked: str):
    previous_line = None
    run = []
    for start, end in _sentences(masked):
        clause = masked[start:end].strip()
        words = _WORD.findall(clause)
        line = masked.rfind("\n", 0, start)
        candidate = (1 <= len(words) <= 4 and clause.endswith(".") and _is_prose(masked, start)
                     and not clause.endswith("..."))
        if not candidate or line != previous_line:
            run = []
        previous_line = line
        if not candidate:
            continue
        run.append((start, end, words))
        if len(run) < 3:
            continue
        first_words = [entry[2][0].lower() for entry in run[-3:]]
        parallel = first_words[0] in _PARALLEL and len(set(first_words)) == 1
        comparative = all(len(entry[2]) == 1 and _COMPARATIVE.fullmatch(entry[2][0]) for entry in run[-3:])
        if parallel or comparative:
            yield _finding(text, run[-3][0], end, _CADENCE)
            run = []


_UI_INSTRUCTION = re.compile(
    r"^\s*(?:to\s+(?P<purpose>[\w ’'-]+?),\s*)?"
    r"(?:please\s+)?(?:click|tap|press|select)\s+(?:the\s+)?(?P<label>.+?)\s*(?:\s+button)?[.!]?\s*$",
    re.I,
)
_UI_USEFUL = re.compile(r"\d|\b(?:until|after|before|if|unless|required|optional|only|error|retry|limit|deadline|format|file size|cannot)\b", re.I)
_UI_STOP = {"a", "an", "the", "your", "this", "button"}
_HEADING_META = re.compile(r"\b(?:explained in simple terms|let['’]s break it down|everything you need to know)\b", re.I)


def _ui_tokens(value: str) -> tuple[str, ...]:
    return tuple(word.lower() for word in _WORD.findall(value) if word.lower() not in _UI_STOP)


def _ui_findings(text: str, structure: dict):
    blocks = structure["blocks"]
    if structure["context"].get("surface") != "ui":
        return
    for block in blocks:
        if block["role"] not in {"body", "instruction", "subheading"}:
            continue
        buttons = {_ui_tokens(control["text"]) for control in blocks
                   if control["role"] == "button" and control["context_id"] == block["context_id"]}
        if not buttons:
            continue
        for sentence in re.finditer(r"[^.!?\n]+(?:[.!?]|$)", block["text"]):
            current = sentence.group()
            if _UI_USEFUL.search(current) or current.lstrip().startswith((">", '"', "“", "«")):
                continue
            match = _UI_INSTRUCTION.fullmatch(current)
            if not match:
                continue
            label = _ui_tokens(match.group("label"))
            purpose = _ui_tokens(match.group("purpose") or "")
            if label and label in buttons and (not purpose or purpose == label):
                start = block["start"] + sentence.start() + len(current) - len(current.lstrip())
                yield _finding(text, start, block["start"] + sentence.end(), _UI)


_QA_SENTENCE = re.compile(
    r"\b(?:audio (?:file )?(?:hash|checksum)|(?:spoken )?(?:words|transcript|speech))"
    r"\s+(?:was |were )?(?:matched|matches|verified|confirmed|corresponded)"
    r"(?:\s+(?:with|against|to))?\s+(?:the )?"
    r"(?:(?:archival|archive|production|recorded|internal)\s+)?(?:manifest|production log|archive record)\b",
    re.I,
)
_METRIC = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:%|ms|milliseconds?|seconds?|minutes?|"
    r"GB|MB|KB|users?|requests?|transactions?|files?|items?|cores?)(?![A-Za-z0-9])",
    re.I,
)


def supported_marketing_claim(sentence: str) -> bool:
    # Evidence within the same sentence is a reason to retain editorial
    # benefit-of-doubt. This is not verification of the numerical claim.
    return bool(_METRIC.search(sentence) and re.search(
        r"\b(?:tested|measured|supports?|handles?|processed|reduced|increased|benchmark(?:ed)?)\b",
        sentence, re.I,
    ))


def editorial_findings(text: str, masked: str, structure: dict | None, *, kind: str):
    yield from _cadence_findings(text, masked)
    if isinstance(kind, str) and kind.strip().lower() in {"landing", "presentation"}:
        for match in _QA_SENTENCE.finditer(masked):
            yield _finding(text, match.start(), match.end(), _INTERNAL_QA)
    if structure is not None:
        yield from _ui_findings(text, structure)
        for block in structure["blocks"]:
            if block["role"] not in {"title", "subheading"}:
                continue
            if _HEADING_META.search(masked[block["start"]:block["end"]]):
                yield _finding(text, block["start"], block["end"], _HEADING)
