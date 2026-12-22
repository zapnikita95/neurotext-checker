"""Shared, bounded quality operations used by REST, CLI and both MCP transports."""
from __future__ import annotations

from .quality_audience import check_audience

OPERATIONS = {
    "audience": {"text", "audience", "kind", "goal", "expected_takeaways", "glossary"},
    "compare": {"original", "revised", "protected_phrases", "required_claims"},
    "corpus": {"documents"},
}
REQUIRED = {"audience": {"text"}, "compare": {"original", "revised"}, "corpus": {"documents"}}


def run_quality(operation: str, payload: dict) -> dict:
    if operation not in OPERATIONS:
        raise ValueError("unknown quality operation")
    if not isinstance(payload, dict) or set(payload) - OPERATIONS[operation] or REQUIRED[operation] - set(payload):
        raise ValueError("invalid quality request fields")
    if operation == "audience":
        return check_audience(**payload)
    if operation == "compare":
        from .fidelity import compare_revisions
        return compare_revisions(**payload)
    from .corpus import analyze_corpus
    return analyze_corpus(**payload)
