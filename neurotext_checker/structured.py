"""Labelled, source-preserving documents and narrow contextual UI checks."""
from __future__ import annotations

import re

ROLES = {"title", "subheading", "body", "instruction", "label", "button"}
MAX_TEXT = 100_000
VERSION = "structured-ui-2026-10-10.1"
HEADING_META = re.compile(r"\b(?:как\s+это\s+работает\s+простыми\s+словами|(?:давайте\s+)?разбер[её]м(?:ся)?\s+(?:простыми\s+словами|по\s+шагам)|объясняем\s+простыми\s+словами)\b", re.I)


def explanatory_headings(structure: dict) -> list[dict]:
    # Only marked headings: a technical body can reasonably explain a process.
    # 'Как это работает' alone is not proof of empty explanation.
    found = []
    for block in structure["blocks"]:
        if block["role"] not in {"title", "subheading"}:
            continue
        for match in HEADING_META.finditer(block["text"]):
            if not any(quote.start() <= match.start() < quote.end()
                       for quote in re.finditer(r'«[^»]*»|“[^”]*”|"[^"]*"', block["text"])):
                found.append(block)
                break
    return found


def normalize_document(document: object) -> tuple[str, dict]:
    if not isinstance(document, dict) or set(document) - {"blocks", "context"}:
        raise ValueError("document must contain blocks and optional context")
    blocks = document.get("blocks")
    context = document.get("context", {})
    if not isinstance(context, dict) or set(context) - {"surface"} or context.get("surface", "article") not in {"article", "ui"}:
        raise ValueError("document.context.surface must be article or ui")
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= 500:
        raise ValueError("document.blocks must contain 1..500 blocks")
    text, spans, ids = "", [], set()
    for block in blocks:
        if not isinstance(block, dict) or set(block) - {"id", "role", "text", "context_id"}:
            raise ValueError("each block requires id, role, text and optional context_id")
        identifier, role, value = block.get("id"), block.get("role"), block.get("text")
        group = block.get("context_id", "default")
        if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 100 or identifier in ids:
            raise ValueError("block ids must be unique non-empty strings of at most 100 characters")
        if not isinstance(role, str) or role not in ROLES or not isinstance(value, str) or not value.strip():
            raise ValueError("each block needs an allowed role and non-empty text")
        if not isinstance(group, str) or not group.strip() or len(group) > 100:
            raise ValueError("context_id must be a non-empty string of at most 100 characters")
        ids.add(identifier)
        if text:
            text += "\n\n"
        prefix = "# " if role == "title" else "## " if role == "subheading" else ""
        text += prefix
        start = len(text)
        text += value
        spans.append({"id": identifier, "role": role, "text": value, "context_id": group, "start": start, "end": len(text)})
        if len(text) > MAX_TEXT:
            raise OverflowError(f"document exceeds {MAX_TEXT} characters")
    return text, {"version": VERSION, "text": text, "blocks": spans, "context": context,
                  "offset_unit": "unicode_codepoints", "rendering": "Markdown heading markers and blank separators; block offsets point to exact submitted text"}


def analysis_mask(text: str, structure: dict) -> str:
    values = list(text)
    for block in structure["blocks"]:
        if block["role"] in {"label", "button"}:
            for index in range(block["start"], block["end"]):
                if values[index] != "\n":
                    values[index] = " "
    return "".join(values)


ACTION = re.compile(r"\b(?:оставьте|введите|укажите|заполните|нажмите|подтвердите|отправьте|выберите|загрузите)\b", re.I)
USEFUL = re.compile(r"\b(?:минут\w*|час\w*|дн\w*|рабоч\w*|размер\w*|формат\w*|необязатель\w*|спам\w*|срок\w*|ошиб\w*|повтор\w*|лимит\w*|прав\w*|соглас\w*|отмен\w*|возврат\w*|комисс\w*|конфиденц\w*|хран\w*|удал\w*|безопас\w*)\b|\b(?:PDF|DOCX|МБ|MB)\b|(?:не\s+)?(?:менее|более|до|от)\s+\d+|\d+\s*(?:символ\w*|знак\w*|файл\w*|₽|руб\w*|%)", re.I)
OBJECTS = (
    (re.compile(r"\b(?:email|e-mail|почт\w*|адрес\w*)\b", re.I), re.compile(r"email|e-mail|почт|адрес", re.I)),
    (re.compile(r"\bзадач\w*\b", re.I), re.compile(r"задач|чем\s+помочь|что\s+нужно", re.I)),
    (re.compile(r"\bкод\w*\b", re.I), re.compile(r"код", re.I)),
    (re.compile(r"\bтелефон\w*\b", re.I), re.compile(r"телефон", re.I)),
    (re.compile(r"\bимя\b", re.I), re.compile(r"имя", re.I)),
    (re.compile(r"\bфайл\w*\b", re.I), re.compile(r"файл|загруз", re.I)),
)


def redundant_ui_blocks(structure: dict) -> list[dict]:
    """Require explicit UI context and same-form controls; never guess from prose."""
    if structure["context"].get("surface") != "ui":
        return []
    found = []
    blocks = structure["blocks"]
    for block in blocks:
        if block["role"] not in {"subheading", "body", "instruction"}:
            continue
        value = block["text"]
        if len(value) > 500:
            continue
        controls = [b for b in blocks if b["context_id"] == block["context_id"] and b["role"] in {"label", "button"}]
        labels = " ".join(b["text"] for b in controls if b["role"] == "label")
        buttons = " ".join(b["text"] for b in controls if b["role"] == "button")
        duplicates = []
        for sentence in re.finditer(r"[^.!?\n]+(?:[.!?]+|$)", value):
            current = sentence.group()
            if USEFUL.search(current):
                continue
            mentioned = [control for mention, control in OBJECTS if mention.search(current)]
            form_only = re.search(r"\b(?:заполните\s+(?:поля\s+)?форм\w*|заполните\s+поля|нажмите\s+[«\"]?отправить)\b", current, re.I)
            action = ACTION.search(current)
            quoted = any(match.start() <= action.start() < match.end()
                         for match in re.finditer(r'«[^»]*»|“[^”]*”|"[^"]*"', current)) if action else False
            duplicate = (action and not quoted and not value.lstrip().startswith(">") and buttons and
                         (mentioned and all(control.search(labels + " " + buttons) for control in mentioned)
                          or form_only and labels and re.search(r"отправ", buttons, re.I)))
            if duplicate:
                leading = len(current) - len(current.lstrip())
                duplicates.append({**block, "start": block["start"] + sentence.start() + leading,
                                   "end": block["start"] + sentence.end()})
        # Generic how/next headings need a following redundant instruction, not
        # merely their wording. A concrete process/deadline remains useful.
        generic = re.fullmatch(r"\s*(?:как это работает|что будет дальше|как отправить заявку)\s*[?:.]?\s*", value, re.I)
        if duplicates:
            found.extend(duplicates)
        elif generic:
            following = blocks[blocks.index(block) + 1:]
            sibling = next((b for b in following if b["context_id"] == block["context_id"] and b["role"] in {"body", "instruction"}), None)
            if sibling and not USEFUL.search(sibling["text"]) and ACTION.search(sibling["text"]):
                objects = [control for mention, control in OBJECTS if mention.search(sibling["text"])]
                if objects and buttons and all(control.search(labels + " " + buttons) for control in objects):
                    found.append(block)
    return found
