"""Conservative, local batch editing; offsets are Python character offsets.

``edit_row(row)`` accepts {id: str|int, text: str, keywords: list[str],
locked: list[str], type: 'card'|'seo'|'post'|'presentation'}. Optional ``proposed_edits`` are
{start: int, end: int, original: str, replacement: str} spans in ORIGINAL text.
Explicit proposals are untrusted editorial suggestions: accepted ones always
require human review. This module never verifies facts or approves publication.
``edit_batch(rows)`` returns results in input order; invalid batch envelopes,
duplicate IDs and aggregate limits raise ValueError. Invalid individual rows
return status='rejected', without altering their text.
"""

from __future__ import annotations

from collections import Counter
import difflib
import re
from typing import Any

from .engine import _mask_ignored, analyze_text

TEXT_TYPES = ("card", "seo", "post", "presentation")
MAX_ROWS = 100
MAX_ROW_CHARS = 20_000
MAX_BATCH_CHARS = 300_000
MAX_PHRASES = 200
MAX_EDITS = 200
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
_NUMBER = re.compile(r"[\w]+(?:[.,:/+%−-][\w]+)*%?", re.UNICODE)
_NUMBER_UNIT = re.compile(
    r"(?<!\w)\d+(?:[.,]\d+)?[ \t\u00a0]*"
    r"(?:Н·м|Нм|Дж|кДж|кВт·ч|Вт·ч|мА[чЧ]|мА·ч|мА/ч|кВт|Вт|Па|кПа|МПа|В|А|Гц|МГц|ГГц|"
    r"кг|мг|г|мл|л|мм|см|км|м|м²|м³|°[CFС]|%|руб\.?|₽|"
    r"лет|год|года|году|годы|дней|дня|день|часов|часа|час|минут|мин|секунд|сек)"
    r"(?![\w²³])", re.IGNORECASE,
)
_QUOTED = re.compile(r'«[^»\n]{1,140}»|"[^"\n]{1,140}"|“[^”\n]{1,140}”')
_SKU = re.compile(r"(?<!\w)[A-ZА-ЯЁ]{2,}[._/-][A-ZА-ЯЁ0-9._/-]+(?!\w)")
_INTRO = re.compile(
    r"(?:Стоит отметить, что|Важно отметить, что)[ \t]+|"
    r"Давайте разбер[её]мся:[ \t]+",
    re.IGNORECASE,
)
# A deliberately small whitelist of independently complete clause predicates.
# Infinitive-led 'Давайте разберёмся в ...' has no safe deletion in this MVP.
_PREDICATE = re.compile(
    r"\b(?:есть|стоит|работает|работают|содержит|содержат|имеет|имеют|включает|включают|"
    r"составляет|составляют|подходит|подходят|помогает|помогают|"
    r"доступен|доступна|доступны|изготовлен|изготовлена|изготовлены|"
    r"выпускает|выпускают|продаёт|продает|продают|выходит|выйдет|"
    r"вышел|вышла|вышли|позволяет|позволяют)\b", re.IGNORECASE,
)


def _count(text: str, phrase: str) -> int:
    """Count all exact occurrences, including overlapping ones."""
    count = 0
    start = text.find(phrase)
    while start >= 0:
        count += 1
        start = text.find(phrase, start + 1)
    return count


def _metadata_chars(row: Any) -> int:
    if not isinstance(row, dict):
        return 0
    count = 0
    for key in ("keywords", "locked"):
        if isinstance(row.get(key), list):
            count += sum(len(p) for p in row[key] if isinstance(p, str))
    if isinstance(row.get("proposed_edits"), list):
        for proposal in row["proposed_edits"]:
            if isinstance(proposal, dict):
                count += sum(len(proposal[k]) for k in ("original", "replacement")
                             if isinstance(proposal.get(k), str))
    return count


def _spans(text: str, phrases: list[str]) -> list[tuple[int, int]]:
    output = []
    for phrase in phrases:
        start = text.find(phrase)
        while start >= 0:
            output.append((start, start + len(phrase)))
            start = text.find(phrase, start + 1)
    return output


def _numbers(text: str) -> Counter:
    return Counter(m.group() for m in _NUMBER.finditer(text) if any(c.isdigit() for c in m.group()))


def _factual_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for pattern in (_NUMBER_UNIT, _QUOTED, _SKU)
            for m in pattern.finditer(text)]


def _invariants(original: str, candidate: str, phrases: list[str]) -> bool:
    return (all(_count(original, p) == _count(candidate, p) for p in phrases)
            and _numbers(original) == _numbers(candidate)
            and Counter(original[a:b] for a, b in _factual_spans(original))
            == Counter(candidate[a:b] for a, b in _factual_spans(candidate))
            and Counter(_URL.findall(original)) == Counter(_URL.findall(candidate)))


def _touches(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < right and end > left if start != end else left < start < right
               for left, right in spans)


def _automatic(text: str) -> list[dict[str, Any]]:
    masked = _mask_ignored(text)
    output = []
    for match in _INTRO.finditer(masked):
        before = masked[:match.start()].rstrip(" \t")
        if before and before[-1] not in ".!?\n":
            continue
        end_sentence = re.search(r"[.!?\n]", masked[match.end():])
        stop = match.end() + end_sentence.start() if end_sentence else len(masked)
        clause = masked[match.end():stop]
        if not clause or not clause[0].isalpha() or not _PREDICATE.search(clause):
            continue
        if re.match(r"(?:если|чтобы|когда|как|почему|что|и|но)\b", clause, re.IGNORECASE):
            continue
        end = match.end() + 1
        output.append({"start": match.start(), "end": end,
                       "original": text[match.start():end],
                       "replacement": text[match.end()].upper(), "source": "automatic"})
    return output


def _presentation_automatic(text: str) -> list[dict[str, Any]]:
    # Same detector as analyze_text, opted into client-presentation editing.
    from .presentation import presentation_candidates
    output = []
    for item in presentation_candidates(text, _mask_ignored(text)):
        if not item.get("safe_delete"):
            continue
        start, end = item["start"], item["end"]
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        if line_end < 0:
            line_end = len(text)
        prefix = text[line_start:start]
        if re.fullmatch(r"[ \t]*[-*+][ \t]+", prefix) and not text[end:line_end].strip():
            start = line_start
            end = min(len(text), line_end + 1)
        elif prefix.strip() and not re.search(r"[.!?]\s*$", prefix):
            # Headings/numbered rows are reviewed as structure, never left as empty markers.
            continue
        if start and text[start-1:start] == " " and text[end:end+1] == " ":
            end += 1
        output.append({"start": start, "end": end, "original": text[start:end],
                       "replacement": "", "source": "automatic", "rule_id": item["id"]})
    return output


def _base(row: Any) -> dict[str, Any]:
    text = row.get("text", "") if isinstance(row, dict) else ""
    text = text if isinstance(text, str) else ""
    return {"id": row.get("id") if isinstance(row, dict) else None,
            "original": text, "clean_text": text, "status": "rejected",
            "edits": [], "diff": "", "rejected_edits": [],
            "missing_keywords": [], "keys_ok": False,
            "remaining_findings": [], "facts_verified": False,
            "publication_assessed": False, "errors": []}


def _validate(row: Any) -> str | None:
    if not isinstance(row, dict):
        return "row must be an object"
    if type(row.get("id")) not in (str, int) or row.get("id") == "":
        return "id must be a nonempty string or integer"
    if not isinstance(row.get("text"), str) or not row["text"].strip():
        return "text must be a nonempty string"
    if len(row["text"]) > MAX_ROW_CHARS:
        return "text exceeds 20000 characters"
    if row.get("type") not in TEXT_TYPES:
        return "type must be card, seo, post or presentation"
    for key in ("keywords", "locked"):
        phrases = row.get(key)
        if (not isinstance(phrases, list) or len(phrases) > MAX_PHRASES
                or any(not isinstance(p, str) or not p.strip() or len(p) > MAX_ROW_CHARS for p in phrases)):
            return f"{key} must be a list of at most 200 nonempty phrases"
    proposals = row.get("proposed_edits", [])
    if not isinstance(proposals, list) or len(proposals) > MAX_EDITS:
        return "proposed_edits must be a list of at most 200 spans"
    if _metadata_chars(row) > MAX_BATCH_CHARS:
        return "phrase and proposal metadata exceeds 300000 characters"
    return None


def edit_row(row: dict[str, Any]) -> dict[str, Any]:
    """Edit one row, rolling back spans that fail exact preservation checks."""
    result = _base(row)
    error = _validate(row)
    if error:
        result["errors"].append(error)
        return result
    original = row["text"]
    result["missing_keywords"] = [p for p in row["keywords"] if p not in original]
    missing_locks = [p for p in row["locked"] if p not in original]
    result["keys_ok"] = not result["missing_keywords"]
    if result["missing_keywords"] or missing_locks:
        result["errors"].append("required phrases missing from input")
        result["missing_locked"] = missing_locks
        return result
    phrases = list(dict.fromkeys(row["keywords"] + row["locked"]))
    protected = _spans(original, phrases)
    protected += _factual_spans(original)
    protected += [(m.start(), m.end()) for m in _URL.finditer(original)]
    protected += [(m.start(), m.end()) for m in _NUMBER.finditer(original) if any(c.isdigit() for c in m.group())]
    candidates = []
    proposals = row.get("proposed_edits", [])
    for proposal in proposals:
        if (not isinstance(proposal, dict) or type(proposal.get("start")) is not int
                or type(proposal.get("end")) is not int
                or not isinstance(proposal.get("original"), str)
                or not isinstance(proposal.get("replacement"), str)):
            result["rejected_edits"].append({"reason": "invalid_span_type"})
            continue
        edit = {key: proposal[key] for key in ("start", "end", "original", "replacement")}
        edit["source"] = "proposed"
        if (not 0 <= edit["start"] < edit["end"] <= len(original)
                or original[edit["start"]:edit["end"]] != edit["original"]
                or len(edit["replacement"]) > MAX_ROW_CHARS):
            result["rejected_edits"].append({**edit, "reason": "span_mismatch"})
        else:
            candidates.append(edit)
    # Explicit spans take precedence over automatic spans touching them.
    automatic_edits = _automatic(original)
    if row["type"] == "presentation":
        automatic_edits += _presentation_automatic(original)
    for automatic in automatic_edits:
        if not _touches(automatic["start"], automatic["end"], [(e["start"], e["end"]) for e in candidates]):
            candidates.append(automatic)
    accepted = []
    for index, edit in enumerate(candidates):
        reason = None
        if any(index != other and _touches(edit["start"], edit["end"], [(e["start"], e["end"])])
               for other, e in enumerate(candidates)):
            reason = "overlapping_spans"
        elif _touches(edit["start"], edit["end"], protected):
            reason = "protected_span"
        else:
            candidate = original[:edit["start"]] + edit["replacement"] + original[edit["end"]:]
            if len(candidate) > MAX_ROW_CHARS or not _invariants(original, candidate, phrases):
                reason = "preservation_failed"
        if reason:
            result["rejected_edits"].append({**edit, "reason": reason})
        elif edit["original"] != edit["replacement"]:
            accepted.append(edit)
    clean = original
    for edit in sorted(accepted, key=lambda e: e["start"], reverse=True):
        clean = clean[:edit["start"]] + edit["replacement"] + clean[edit["end"]:]
    if len(clean) > MAX_ROW_CHARS or not _invariants(original, clean, phrases):
        result["rejected_edits"].extend({**e, "reason": "combined_preservation_failed"} for e in accepted)
        accepted, clean = [], original
    findings = [f.as_dict() for f in analyze_text(clean, kind="presentation" if row["type"] == "presentation" else "article").findings]
    result.update(clean_text=clean, edits=sorted(accepted, key=lambda e: e["start"]),
                  remaining_findings=findings,
                  diff="\n".join(difflib.unified_diff(original.splitlines(), clean.splitlines(),
                                                    fromfile="original", tofile="clean_text", lineterm="")))
    result["status"] = ("review_required" if findings or result["rejected_edits"] or proposals
                        else "fixed" if accepted else "unchanged")
    return result


def edit_batch(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Edit at most 100 rows / 300000 input text characters, preserving order."""
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError("batch must be a list of at most 100 rows")
    if sum(len(r["text"]) for r in rows if isinstance(r, dict) and isinstance(r.get("text"), str)) > MAX_BATCH_CHARS:
        raise ValueError("batch exceeds 300000 text characters")
    if sum(_metadata_chars(r) for r in rows) > MAX_BATCH_CHARS:
        raise ValueError("batch metadata exceeds 300000 characters")
    ids = [r["id"] for r in rows if isinstance(r, dict) and type(r.get("id")) in (str, int)]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate row IDs")
    return [edit_row(row) for row in rows]
