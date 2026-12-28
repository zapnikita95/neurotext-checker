"""Local stdio MCP for Cursor/Codex — same tool names as the cloud service.

Uses the on-disk engine (no network, no Bearer). Batch/suggest that need the
cloud volume still go through the HTTP endpoint when configured.
Run only via the ASCII launcher under %USERPROFILE%\\.neurotext-checker so
clients never spawn a process whose argv contains Cyrillic Desktop paths.
"""
from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from .engine import analyze_text as engine_analyze
from .engine import get_rule_sets
from .landing_brief import parse_kind
from .quality import run_quality


mcp = FastMCP("Neurotext Checker")


def _report(
    text: str | None = None,
    source: str = "<text>",
    kind: str = "article",
    document: dict | None = None,
    language: str = "auto",
) -> dict[str, Any]:
    if document is None:
        if not isinstance(text, str):
            raise ValueError("text must be a string")
    elif text is not None:
        raise ValueError("submit text or document, not both")
    report = engine_analyze(text, source, kind=parse_kind(kind), document=document, language=language)
    return report.as_dict()


@mcp.tool()
def analyze_text(
    text: str | None = None,
    source: str = "<text>",
    kind: str = "article",
    document: dict | None = None,
    language: str = "auto",
) -> dict[str, Any]:
    """Check Russian or English text style. Use language=auto, ru or en. For client reports, presentations, slides and partner-facing UI use check_client_presentation, or explicitly kind=presentation (landing also enables these checks). kind=publication checks editorial article structure. Submit text OR document with labelled blocks. No model call or automatic editing."""
    return _report(text=text, source=source, kind=kind, document=document, language=language)


@mcp.tool()
def check_client_presentation(
    text: str | None = None,
    source: str = "<text>",
    document: dict | None = None,
    language: str = "auto",
) -> dict[str, Any]:
    """Check client/partner reports, presentations, slides and business UI. Always enables presentation.* checks; no kind argument is needed."""
    return _report(text=text, source=source, kind="presentation", document=document, language=language)


@mcp.tool()
def check_audience_quality(text: str, audience: str = "newcomer", kind: str = "article",
                           goal: str = "", expected_takeaways: list[str] | None = None,
                           glossary: dict[str, str] | None = None, language: str = "auto") -> dict:
    """Reader-oriented review with evidence for questions, takeaways and unexplained terms; no model calls or comprehension certification."""
    return run_quality("audience", {"text": text, "audience": audience, "kind": kind,
                   "goal": goal, "expected_takeaways": expected_takeaways, "glossary": glossary, "language": language})


@mcp.tool()
def check_delivery_quality(audience: str, goal: str, expected_takeaways: list[str],
                           text: str | None = None, document: dict | None = None,
                           kind: str = "publication", glossary: dict[str, str] | None = None,
                           language: str = "auto") -> dict:
    """Check style and reader evidence together; audience, goal and key takeaways are required. No model calls."""
    return run_quality("delivery", {"text": text, "document": document, "audience": audience,
                   "goal": goal, "expected_takeaways": expected_takeaways, "kind": kind,
                   "glossary": glossary, "language": language})


@mcp.tool()
def compare_text_revisions(original: str, revised: str, protected_phrases: list[str] | None = None,
                           required_claims: list[str] | None = None) -> dict:
    """Compare source and revision for protected details and claim changes. No factual or semantic certification."""
    return run_quality("compare", {"original": original, "revised": revised,
                   "protected_phrases": protected_phrases, "required_claims": required_claims})


@mcp.tool()
def analyze_text_corpus(documents: list[dict]) -> dict:
    """Stateless rule-frequency and repeated-template analysis over up to 100 labelled documents."""
    return run_quality("corpus", {"documents": documents})


@mcp.tool()
def get_rules(language: str = "ru") -> dict[str, Any]:
    """List builtin/custom regexes and conditional_rules from the shared engine."""
    return {
        **get_rule_sets(language=language),
        "mutable": False,
        "transport": "local-stdio",
        "client_presentation": {
            "tool": "check_client_presentation",
            "kind": "presentation",
        },
    }


@mcp.tool()
def budget_status() -> dict[str, Any]:
    """Local stdio has no advisor budget ledger; returns a clear disabled status."""
    return {
        "enabled": False,
        "transport": "local-stdio",
        "note": "Advisor budget lives on the cloud service; use neurotext-cloud MCP or REST.",
    }


@mcp.tool()
def suggest_edits(text: str, allow_external: bool = False) -> dict[str, Any]:
    """Local stdio does not call OpenRouter. Refuse paid/external suggestions here."""
    if allow_external:
        raise ValueError(
            "local-stdio MCP refuses allow_external=true; use cloud MCP suggest_edits"
        )
    report = _report(text=text, kind="article")
    return {
        "external_processing": False,
        "suggestions": [],
        "findings": report.get("findings", []),
        "note": "Rule findings only. For model suggestions use cloud MCP with allow_external.",
    }


def main() -> None:
    # Optional override so a copied tree still resolves rules.
    if not os.environ.get("NEUROTEXT_RULES_PATH"):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rules = os.path.join(here, "rules")
        if os.path.isdir(rules):
            os.environ.setdefault("NEUROTEXT_CHECKER_ROOT", here)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
