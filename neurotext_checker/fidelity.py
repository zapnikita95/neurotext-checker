"""Deterministic revision comparison; every difference is an editorial candidate."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
import hashlib
import re

from .batch_editor import (
    MAX_BATCH_CHARS, MAX_PHRASES, MAX_ROW_CHARS, _NUMBER, _NUMBER_UNIT,
    _QUOTED, _SKU, _URL, _spans,
)
from .engine import _content_stems, _mask_ignored, _sentences


_POLARITY = re.compile(
    r"\b(?:не|ни|нет|без|нельзя|невозможно|никогда|никто|ничто|ничего|"
    r"запрещ\w*|отсутств\w*|необязательн\w*|недопустим\w*|"
    r"not|no|never|without|cannot|[a-z]+n['’]t)\b",
    re.IGNORECASE,
)
# The batch guard already protects short quoted strings. Include longer and
# multiline quoted fragments here because this checker reviews whole revisions.
_LONG_QUOTE = re.compile(r'«[^»]+»|"[^"\n]+"|“[^”]+”')
_SIGNED_NUMBER = re.compile(r"(?<!\w)[+−-]\d+(?:[.,]\d+)?%?(?!\w)")
_LATIN_QUANTITY = re.compile(
    r"(?<!\w)[+−-]?\d+(?:[.,]\d+)?[ \t\u00a0]*(?:kg|mg|g|ml|l|mm|cm|km|m²|m³|m|"
    r"kWh|Wh|kW|W|mAh|Pa|kPa|MPa|V|A|Hz|MHz|GHz|°[CF]|%|USD|EUR|"
    r"years?|days?|hours?|minutes?|seconds?)(?![\w²³])",
    re.IGNORECASE,
)
_MAX_PAIR_CANDIDATES = 64
_MAX_PHRASE_EVIDENCE = 50


def _span(text: str, start: int, end: int) -> dict:
    return {"start": start, "end": end, "fragment": text[start:end]}


def _stable_id(category: str, *parts: object) -> str:
    value = "\0".join(str(part) for part in (category, *parts))
    return f"fidelity.{category}.{hashlib.sha256(value.encode('utf-8')).hexdigest()[:16]}"


def _validate_phrases(value: list[str] | None, name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_PHRASES or any(
        not isinstance(phrase, str) or not phrase.strip() or len(phrase) > MAX_ROW_CHARS
        for phrase in value
    ):
        raise ValueError(f"{name} must be a list of at most {MAX_PHRASES} nonempty phrases")
    return list(dict.fromkeys(value))


def _phrase_records(original: str, revised: str, values: list[str]) -> list[dict]:
    records = []
    for value in values:
        before = _spans(original, [value])
        after = _spans(revised, [value])
        if not before:
            status = "missing_from_original"
        elif not after:
            status = "missing_from_revised"
        elif len(before) != len(after):
            status = "count_changed"
        else:
            status = "preserved"
        records.append({"value": value, "status": status, "original_count": len(before),
                        "revised_count": len(after),
                        "original_spans": [_span(original, *pair) for pair in before[:_MAX_PHRASE_EVIDENCE]],
                        "revised_spans": [_span(revised, *pair) for pair in after[:_MAX_PHRASE_EVIDENCE]],
                        "evidence_truncated": max(len(before), len(after)) > _MAX_PHRASE_EVIDENCE})
    return records


def _literal_groups(text: str) -> dict[str, dict[str, list[dict]]]:
    patterns = {
        "number": _NUMBER,
        "quantity": _NUMBER_UNIT,
        "url": _URL,
        "quote": _QUOTED,
        "identifier": _SKU,
        "polarity": _POLARITY,
    }
    groups: dict[str, dict[str, list[dict]]] = {}
    for category, pattern in patterns.items():
        matches = list(pattern.finditer(text))
        if category == "number":
            matches = [match for match in matches if any(char.isdigit() for char in match.group())]
            matches.extend(_SIGNED_NUMBER.finditer(text))
        elif category == "quantity":
            matches.extend(_LATIN_QUANTITY.finditer(text))
        elif category == "quote":
            matches.extend(_LONG_QUOTE.finditer(text))
        values: dict[str, list[dict]] = defaultdict(list)
        seen = set()
        matches.sort(key=lambda match: (match.start(), match.end()))
        for match in matches:
            offsets = (match.start(), match.end())
            if offsets in seen:
                continue
            seen.add(offsets)
            values[match.group()].append(_span(text, match.start(), match.end()))
        groups[category] = dict(values)
    return groups


def _literal_changes(original: str, revised: str) -> list[dict]:
    before, after = _literal_groups(original), _literal_groups(revised)
    changes = []
    for category in before:
        old, new = before[category], after[category]
        for value in dict.fromkeys([*old, *new]):
            old_spans, new_spans = old.get(value, []), new.get(value, [])
            if len(old_spans) == len(new_spans):
                continue
            change = "removed" if not new_spans else "added" if not old_spans else "count_changed"
            changes.append({"id": _stable_id(category, change, value), "category": category,
                            "change": change, "value": value, "original_count": len(old_spans),
                            "revised_count": len(new_spans), "original_spans": old_spans,
                            "revised_spans": new_spans})
    return changes


@dataclass(frozen=True)
class _Claim:
    order: int
    span: dict
    normalized: str
    stems: frozenset[str]
    polarity: tuple[str, ...]


def _claims(text: str) -> list[_Claim]:
    claims = []
    masked = _mask_ignored(text)
    for order, (start, end) in enumerate(_sentences(masked)):
        while end > start and text[end - 1].isspace():
            end -= 1
        fragment = text[start:end]
        normalized = re.sub(r"\s+", " ", fragment).strip()
        claims.append(_Claim(order, _span(text, start, end), normalized,
                             frozenset(_content_stems(masked[start:end])),
                             tuple(match.group().casefold() for match in _POLARITY.finditer(fragment))))
    return claims


def _unmatched(before: list[_Claim], after: list[_Claim]) -> tuple[list[_Claim], list[_Claim]]:
    """Match exact normalized sentences as a multiset, including moved sentences."""
    available: dict[str, deque[int]] = defaultdict(deque)
    for index, claim in enumerate(after):
        available[claim.normalized].append(index)
    used = set()
    removed = []
    for claim in before:
        if available[claim.normalized]:
            used.add(available[claim.normalized].popleft())
        else:
            removed.append(claim)
    return removed, [claim for index, claim in enumerate(after) if index not in used]


def _similarity(left: _Claim, right: _Claim) -> float:
    denominator = len(left.stems) + len(right.stems)
    return 2 * len(left.stems & right.stems) / denominator if denominator else 0.0


def _candidate_pairs(before: list[_Claim], after: list[_Claim]) -> tuple[list[tuple[int, int, float]], bool]:
    """Pair only mutual unique best lexical candidates; ties remain add/remove candidates."""
    by_stem: dict[str, list[int]] = defaultdict(list)
    for index, claim in enumerate(after):
        for stem in claim.stems:
            by_stem[stem].append(index)
    scores_left: dict[int, list[tuple[int, float]]] = defaultdict(list)
    scores_right: dict[int, list[tuple[int, float]]] = defaultdict(list)
    limited = False
    for index, claim in enumerate(before):
        candidates = set()
        for stem in claim.stems:
            candidates.update(by_stem.get(stem, ()))
        if len(candidates) > _MAX_PAIR_CANDIDATES:
            limited = True
            candidates = set(sorted(candidates, key=lambda idx: (abs(after[idx].order - claim.order), idx))[:_MAX_PAIR_CANDIDATES])
        for other in sorted(candidates):
            score = _similarity(claim, after[other])
            if score >= 0.4:
                scores_left[index].append((other, score))
                scores_right[other].append((index, score))

    def unique_best(values: list[tuple[int, float]]) -> tuple[int, float] | None:
        if not values:
            return None
        highest = max(score for _, score in values)
        best = [(index, score) for index, score in values if score == highest]
        return best[0] if len(best) == 1 else None

    pairs = []
    for left, values in sorted(scores_left.items()):
        best = unique_best(values)
        if best is not None and unique_best(scores_right[best[0]]) == (left, best[1]):
            pairs.append((left, best[0], best[1]))
    return pairs, limited


def _claim_record(change: str, original: _Claim | None, revised: _Claim | None,
                  similarity: float | None = None) -> dict:
    original_spans = [original.span] if original else []
    revised_spans = [revised.span] if revised else []
    original_polarity = list(original.polarity) if original else []
    revised_polarity = list(revised.polarity) if revised else []
    return {"id": _stable_id("claim", change,
                             original.span["start"] if original else "",
                             original.normalized if original else "",
                             revised.span["start"] if revised else "",
                             revised.normalized if revised else ""),
            "change": change, "original_spans": original_spans, "revised_spans": revised_spans,
            "lexical_similarity": round(similarity, 3) if similarity is not None else None,
            "original_polarity": original_polarity, "revised_polarity": revised_polarity,
            "polarity_changed": Counter(original_polarity) != Counter(revised_polarity),
            "meaning_assessed": False}


def _claim_changes(original: str, revised: str) -> tuple[list[dict], bool]:
    before, after = _unmatched(_claims(original), _claims(revised))
    pairs, limited = _candidate_pairs(before, after)
    paired_before = {left for left, _, _ in pairs}
    paired_after = {right for _, right, _ in pairs}
    changes = [_claim_record("rewritten", before[left], after[right], score)
               for left, right, score in pairs]
    changes.extend(_claim_record("removed", claim, None) for index, claim in enumerate(before)
                   if index not in paired_before)
    changes.extend(_claim_record("added", None, claim) for index, claim in enumerate(after)
                   if index not in paired_after)
    return changes, limited


def compare_revisions(original: str, revised: str, *, protected_phrases: list[str] | None = None,
                      required_claims: list[str] | None = None) -> dict:
    """Compare literal evidence and lexical sentence differences without judging meaning.

    Required claims are checked as exact supplied text, never as verified facts.
    Equal literal counts do not prove that the relationship between facts survived.
    Evidence offsets are Unicode code points in the indicated original revision.
    """
    if not isinstance(original, str) or not isinstance(revised, str):
        raise ValueError("original and revised must be strings")
    if len(original) > MAX_ROW_CHARS or len(revised) > MAX_ROW_CHARS:
        raise ValueError(f"each revision must not exceed {MAX_ROW_CHARS} characters")
    protected = _validate_phrases(protected_phrases, "protected_phrases")
    required = _validate_phrases(required_claims, "required_claims")
    if sum(map(len, [*protected, *required])) > MAX_BATCH_CHARS:
        raise ValueError("phrase metadata exceeds 300000 characters")
    protected_records = _phrase_records(original, revised, protected)
    required_records = _phrase_records(original, revised, required)
    literal_changes = _literal_changes(original, revised)
    claims, matching_limited = _claim_changes(original, revised)
    protected_issues = sum(row["status"] != "preserved" for row in protected_records)
    required_issues = sum(row["status"] != "preserved" for row in required_records)
    text_changed = original != revised
    return {"schema_version": 1, "kind": "revision_fidelity", "original_chars": len(original),
            "revised_chars": len(revised), "protected_phrases": protected_records,
            "required_claims": required_records, "literal_changes": literal_changes,
            "claim_changes": claims,
            "summary": {"text_changed": text_changed, "protected_issues": protected_issues,
                        "required_claim_issues": required_issues, "literal_changes": len(literal_changes),
                        "claims_removed": sum(row["change"] == "removed" for row in claims),
                        "claims_added": sum(row["change"] == "added" for row in claims),
                        "claims_rewritten": sum(row["change"] == "rewritten" for row in claims),
                        "polarity_changes": sum(row["polarity_changed"] for row in claims),
                        "matching_limited": matching_limited},
            "review_required": bool(text_changed or protected_issues or required_issues),
            "facts_verified": False, "semantic_equivalence_assessed": False,
            "publication_assessed": False, "model_calls": 0}
