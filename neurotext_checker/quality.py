"""Shared, bounded quality operations used by REST, CLI and both MCP transports."""
from __future__ import annotations

from .quality_audience import check_audience
from .engine import analyze_text
from .structured import normalize_document

OPERATIONS = {
    "audience": {"text", "audience", "kind", "goal", "expected_takeaways", "glossary", "language"},
    "delivery": {"text", "document", "audience", "kind", "goal", "expected_takeaways", "glossary", "language"},
    "compare": {"original", "revised", "protected_phrases", "required_claims"},
    "corpus": {"documents"},
}
REQUIRED = {"delivery": {"audience", "goal", "expected_takeaways"}, "audience": {"text"}, "compare": {"original", "revised"}, "corpus": {"documents"}}


def check_delivery(*, audience: str, goal: str, expected_takeaways: list[str],
                   text: str | None = None, document: dict | None = None,
                   kind: str = "publication", glossary: dict | None = None,
                   language: str = "auto") -> dict:
    """Require a reader brief and evaluate style and comprehension in one call."""
    if (text is None) == (document is None):
        raise ValueError("submit text or document, not both")
    if not isinstance(goal, str) or not goal.strip() or not expected_takeaways:
        raise ValueError("goal and at least one expected takeaway are required")
    rendered = normalize_document(document)[0] if document is not None else text
    audience_report = check_audience(rendered, audience=audience, kind=kind, goal=goal,
                                     expected_takeaways=expected_takeaways, glossary=glossary,
                                     language=language)
    style = analyze_text(text, kind=kind, document=document, language=language).as_dict()
    needs_review = bool(style["findings"]) or audience_report["status"] == "needs_review"
    return {"schema_version": 1, "kind": "delivery_quality", "language": style["language"],
            "status": "needs_review" if needs_review else "ready_for_reader_review",
            "style": style, "audience": audience_report, "review_required": True,
            "human_comprehension_verified": False, "publication_assessed": False, "model_calls": 0}


def run_quality(operation: str, payload: dict) -> dict:
    if operation not in OPERATIONS:
        raise ValueError("unknown quality operation")
    if not isinstance(payload, dict) or set(payload) - OPERATIONS[operation] or REQUIRED[operation] - set(payload):
        raise ValueError("invalid quality request fields")
    if operation == "audience":
        return check_audience(**payload)
    if operation == "delivery":
        return check_delivery(**payload)
    if operation == "compare":
        from .fidelity import compare_revisions
        return compare_revisions(**payload)
    from .corpus import analyze_corpus
    return analyze_corpus(**payload)
