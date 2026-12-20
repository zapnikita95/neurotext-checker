"""Separate localhost/stdio batch-product MCP, with no external model calls.

Run python -m neurotext_checker.batch_mcp using the cloud optional dependencies.
"""
from mcp.server.fastmcp import FastMCP
from .batch_editor import edit_batch, MAX_ROWS, MAX_ROW_CHARS, MAX_BATCH_CHARS, TEXT_TYPES

mcp = FastMCP("Пакетный редактор ТЗ")

@mcp.tool()
def edit_text_batch(rows: list[dict]) -> dict:
    """Edit card/seo/post/presentation rows with id,text,keywords,locked; return exact diff and unsafe-edit rejections.

    Keys are exact case-sensitive phrases. Missing input keys reject a row.
    Proposed edits require original character offsets and human review.
    Does not verify facts or approve publication; no data goes to an LLM.
    """
    return {"results": edit_batch(rows), "external_processing": False}

@mcp.tool()
def batch_editor_contract() -> dict:
    """Return batch limits and preservation contract, including editorial limitations."""
    return {"max_rows": MAX_ROWS, "max_row_characters": MAX_ROW_CHARS,
            "max_batch_characters": MAX_BATCH_CHARS,
            "required_fields": ["id", "text", "keywords", "locked", "type"],
            "types": list(TEXT_TYPES), "exact_case_sensitive_keys": True,
            "external_processing": False, "facts_verified": False,
            "publication_assessed": False}

if __name__ == "__main__":
    mcp.run(transport="stdio")
