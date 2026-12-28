"""Bounded, deterministic reporting for recurring editorial findings in a corpus."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib

from .batch_editor import MAX_BATCH_CHARS, MAX_ROW_CHARS, MAX_ROWS
from .engine import (WORD_RE, _content_stems, _is_prose, _mask_ignored, _sentences,
                     analyze_text, load_rules, resolve_language)
from .landing_brief import parse_kind


_MAX_METADATA_CHARS = 200
_MAX_REPRESENTATIVES = 5


@dataclass(frozen=True)
class _Document:
    id: str | int
    text: str
    kind: str
    source: str | None
    model: str | None
    language: str


def _validate_metadata(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > _MAX_METADATA_CHARS:
        raise ValueError(f"{field} must be a nonempty string of at most {_MAX_METADATA_CHARS} characters")
    return value


def _validate_documents(documents: list[dict]) -> list[_Document]:
    if not isinstance(documents, list) or not 1 <= len(documents) <= MAX_ROWS:
        raise ValueError(f"documents must be a list of 1–{MAX_ROWS} document objects")
    validated = []
    identifiers = set()
    total_chars = 0
    for index, document in enumerate(documents):
        if not isinstance(document, dict):
            raise ValueError(f"documents[{index}] must be an object")
        identifier = document.get("id")
        if isinstance(identifier, str):
            _validate_metadata(identifier, f"documents[{index}].id")
        elif type(identifier) is not int:
            raise ValueError(f"documents[{index}].id must be a string or integer")
        if identifier in identifiers:
            raise ValueError(f"documents[{index}].id must be unique")
        text = document.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_ROW_CHARS:
            raise ValueError(f"documents[{index}].text must be nonempty and at most {MAX_ROW_CHARS} characters")
        total_chars += len(text)
        if total_chars > MAX_BATCH_CHARS:
            raise ValueError(f"documents must contain at most {MAX_BATCH_CHARS} characters in total")
        identifiers.add(identifier)
        validated.append(_Document(identifier, text, parse_kind(document.get("kind")),
                                   _validate_metadata(document.get("source"), f"documents[{index}].source"),
                                   _validate_metadata(document.get("model"), f"documents[{index}].model"),
                                   resolve_language(text, document.get("language", "auto"))))
    return validated


def _rate(occurrences: int, words: int) -> float | None:
    return round(occurrences * 1000 / words, 3) if words else None


def _aggregate(documents: list[dict]) -> dict:
    words = sum(row["analyzed_words"] for row in documents)
    findings = sum(row["findings"] for row in documents)
    return {"document_count": len(documents), "analyzed_words": words, "findings": findings,
            "affected_documents": sum(row["findings"] > 0 for row in documents),
            "findings_per_1000_words": _rate(findings, words)}


def _groups(documents: list[dict], attribute: str) -> list[dict]:
    grouped = defaultdict(list)
    for document in documents:
        grouped[document[attribute]].append(document)
    groups = []
    for key, rows in sorted(grouped.items(), key=lambda item: (item[0] is None, item[0] or "")):
        aggregate = _aggregate(rows)
        counts: Counter[str] = Counter()
        affected: Counter[str] = Counter()
        for row in rows:
            counts.update(row["rule_counts"])
            affected.update(row["rule_counts"].keys())
        frequencies = [{"rule_id": rule_id, "occurrences": count,
                        "affected_documents": affected[rule_id],
                        "per_1000_words": _rate(count, aggregate["analyzed_words"])}
                       for rule_id, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]
        groups.append({"value": key, **aggregate, "rule_frequencies": frequencies})
    return groups


def _span(document: _Document, start: int, end: int) -> dict:
    return {"document_id": document.id, "start": start, "end": end, "fragment": document.text[start:end]}


def _representatives(spans: list[dict]) -> list[dict]:
    """Prefer one occurrence from each affected document before additional samples."""
    distinct: dict[str | int, dict] = {}
    for span in spans:
        distinct.setdefault(span["document_id"], span)
    return list(distinct.values())[:_MAX_REPRESENTATIVES]


@dataclass(frozen=True)
class _TemplateOccurrence:
    signature: str
    span: dict
    opener_span: dict


def _template_occurrences(document: _Document) -> list[tuple[str, _TemplateOccurrence]]:
    """Use actual prose spans and literal word sequences; punctuation/case may vary."""
    masked = _mask_ignored(document.text)
    occurrences = []
    for start, end in _sentences(masked):
        if not _is_prose(masked, start) or document.text[start:end].lstrip().startswith(('«', '"', '“')):
            continue
        matches = list(WORD_RE.finditer(masked[start:end]))
        if len(matches) < 6:
            continue
        words = [match.group().casefold().replace("ё", "е") for match in matches]
        opener = " ".join(words[:5])
        # A long phrase with informative words is a better candidate than a generic
        # opening such as a sequence of function words shared across many texts.
        if len(_content_stems(opener)) < 2:
            continue
        signature = " ".join(words)
        opener_span = _span(document, start + matches[0].start(), start + matches[4].end())
        occurrences.append((opener, _TemplateOccurrence(signature, _span(document, start, end), opener_span)))
    return occurrences


def _template_id(template_type: str, template: str) -> str:
    digest = hashlib.sha256(template.encode("utf-8")).hexdigest()[:16]
    return f"corpus.template.{template_type}.{digest}"


def _template_record(template_type: str, template: str, spans: list[dict]) -> dict:
    return {"id": _template_id(template_type, template), "template_type": template_type,
            "template": template, "occurrences": len(spans),
            "affected_documents": len({span["document_id"] for span in spans}),
            "representative_spans": _representatives(spans)}


def _repeated_templates(documents: list[_Document]) -> list[dict]:
    signatures: dict[str, list[dict]] = defaultdict(list)
    openers: dict[str, list[_TemplateOccurrence]] = defaultdict(list)
    for document in documents:
        for opener, occurrence in _template_occurrences(document):
            signatures[occurrence.signature].append(occurrence.span)
            openers[opener].append(occurrence)
    templates = []
    for signature, spans in signatures.items():
        if len({span["document_id"] for span in spans}) >= 2:
            templates.append(_template_record("sentence", signature, spans))
    for opener, occurrences in openers.items():
        spans = [occurrence.opener_span for occurrence in occurrences]
        if (len({span["document_id"] for span in spans}) >= 2
                and len({occurrence.signature for occurrence in occurrences}) >= 2):
            templates.append(_template_record("opener", opener, spans))
    return sorted(templates, key=lambda row: (-row["affected_documents"], -row["occurrences"], row["id"]))


def analyze_corpus(documents: list[dict]) -> dict:
    """Analyze each document through the current shared engine and group exact evidence.

    Repeated text is a candidate for editorial review. The report does not infer a
    model's authorship, assess facts, or automatically learn new rules.
    """
    validated = _validate_documents(documents)
    rules_by_language = {language: load_rules(language=language) for language in {doc.language for doc in validated}}
    document_rows = []
    rule_spans: dict[str, list[dict]] = defaultdict(list)
    categories = {}
    for document in validated:
        report = analyze_text(document.text, source=str(document.id), rules=rules_by_language[document.language], kind=document.kind, language=document.language)
        findings = report.findings
        for finding in findings:
            rule_spans[finding.id].append(_span(document, finding.start, finding.end))
            categories[finding.id] = finding.category
        document_rows.append({"id": document.id, "kind": document.kind, "source": document.source,
                              "model": document.model, "language": document.language, "analyzed_words": report.analyzed_words,
                              "findings": len(findings), "risk_percent": report.risk_percent,
                              "rule_counts": dict(sorted(Counter(finding.id for finding in findings).items())),
                              "review_required": report.as_dict()["review_required"],
                              "findings_per_1000_words": _rate(len(findings), report.analyzed_words)})
    aggregate = _aggregate(document_rows)
    frequencies = []
    for rule_id, spans in rule_spans.items():
        frequencies.append({"rule_id": rule_id, "category": categories[rule_id],
                            "occurrences": len(spans),
                            "affected_documents": len({span["document_id"] for span in spans}),
                            "per_1000_words": _rate(len(spans), aggregate["analyzed_words"]),
                            "representative_spans": _representatives(spans)})
    frequencies.sort(key=lambda row: (-row["occurrences"], -row["affected_documents"], row["rule_id"]))
    templates = _repeated_templates(validated)
    return {"schema_version": 1, "kind": "corpus_analysis", "aggregate": aggregate,
            "documents": document_rows, "rule_frequencies": frequencies,
            "groups": {"source": _groups(document_rows, "source"), "model": _groups(document_rows, "model"), "language": _groups(document_rows, "language")},
            "repeated_templates": templates,
            "review_required": any(row["review_required"] for row in document_rows) or bool(templates),
            "facts_verified": False, "publication_assessed": False, "model_calls": 0}
