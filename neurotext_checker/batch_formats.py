"""Bounded, dependency-free batch XLSX and text-package adapters.

Only text values are written to Excel; no user value becomes a formula or path.
"""
from __future__ import annotations

import io
import json
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET

MAX_UPLOAD = 1024 * 1024
MAX_UNPACKED = 5 * 1024 * 1024
MAX_ROWS = 100
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
REQUIRED_FIELDS = ("id", "original", "clean_text", "status", "edits", "diff",
                   "missing_keywords", "keys_ok", "errors")
EXTRA_DEFAULTS = {"rejected_edits": [], "remaining_findings": [],
                  "facts_verified": False, "publication_assessed": False}
FIELDS = REQUIRED_FIELDS + tuple(EXTRA_DEFAULTS)
INPUT_FIELDS = ("id", "text", "keywords", "locked", "type")
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_EXCEL_ESCAPE = re.compile(r"_x([0-9a-fA-F]{4})_")


def _excel_text(value: str) -> str:
    # One substitution pass preserves escaped underscores (_x005F_x0041_).
    decoded = _EXCEL_ESCAPE.sub(lambda match: chr(int(match[1], 16)), value)
    try:
        return decoded.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    except UnicodeError as exc:
        raise ValueError("Некорректные символы в строке XLSX") from exc


def _xml(data: bytes) -> ET.Element:
    # Decode before inspecting declarations, including UTF-16 XML documents.
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        source = data.decode(encoding)
        if "\x00" in source:
            raise ValueError("Некорректная кодировка XML в XLSX")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", source, re.I):
            raise ValueError("DTD и ENTITY в XLSX запрещены")
        return ET.fromstring(source)
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("Некорректный XML в XLSX") from exc


def _safe_name(name: str) -> bool:
    return bool(name) and not (name.startswith("/") or "\\" in name or ":" in name
                              or any(p in ("", ".", "..") for p in name.rstrip("/").split("/")))


def _list_cell(value: str) -> list[str]:
    if not value.strip():
        return []
    if value.lstrip().startswith("["):
        try:
            result = json.loads(value)
        except (ValueError, RecursionError) as exc:
            raise ValueError("keywords и locked должны содержать список строк") from exc
        if not isinstance(result, list) or not all(isinstance(v, str) for v in result):
            raise ValueError("keywords и locked должны содержать список строк")
        return result
    return [p.strip() for p in value.split("|") if p.strip()]


def import_xlsx(data: bytes) -> list[dict]:
    """Read the first workbook worksheet, preserving string IDs and whitespace."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_UPLOAD:
        raise ValueError("Размер XLSX должен быть не более 1 МБ")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 50 or sum(e.file_size for e in entries) > MAX_UNPACKED:
                raise ValueError("XLSX превышает лимит распаковки (5 МБ, 50 файлов)")
            names = [e.filename for e in entries]
            if len(set(names)) != len(names) or any(not _safe_name(n) for n in names):
                raise ValueError("Небезопасные пути в XLSX")
            if any("vbaproject" in n.lower() or n.lower().startswith("xl/externallinks/") for n in names):
                raise ValueError("Макросы и внешние связи XLSX запрещены")
            documents = {}
            for entry in entries:
                if entry.flag_bits & 1:
                    raise ValueError("Зашифрованный XLSX не поддерживается")
                if entry.filename.endswith((".xml", ".rels")):
                    root = _xml(archive.read(entry))
                    documents[entry.filename] = root
                    for node in root.iter():
                        if node.tag == f"{{{NS}}}f":
                            raise ValueError("Формулы при импорте XLSX не поддерживаются")
                        if node.tag == f"{{{PKG}}}Relationship" and (
                            node.get("TargetMode", "").lower() == "external"
                            or "externalLink" in node.get("Type", "")
                            or ":" in node.get("Target", "")
                        ):
                            raise ValueError("Внешние связи XLSX запрещены")
                        if node.tag.rsplit("}", 1)[-1] in ("Override", "Default") and "macroEnabled" in node.get("ContentType", ""):
                            raise ValueError("Макросы XLSX запрещены")
            workbook = documents.get("xl/workbook.xml")
            relationships = documents.get("xl/_rels/workbook.xml.rels")
            if workbook is None or relationships is None:
                raise ValueError("В XLSX отсутствует книга")
            first = workbook.find(f"{{{NS}}}sheets/{{{NS}}}sheet")
            if first is None:
                raise ValueError("В XLSX отсутствует лист")
            link = next((r for r in relationships if r.get("Id") == first.get(f"{{{REL}}}id")), None)
            if link is None or not link.get("Type", "").endswith("/worksheet"):
                raise ValueError("Некорректная связь листа XLSX")
            target = link.get("Target", "")
            # Relative '..' is valid OOXML only when normalization stays in xl.
            path = posixpath.normpath("xl/" + target) if not target.startswith("/") else target[1:]
            if not _safe_name(path) or not path.startswith("xl/") or "\\" in target or ":" in target:
                raise ValueError("Небезопасный путь листа XLSX")
            sheet = documents.get(path)
            if sheet is None:
                raise ValueError("Лист XLSX не найден")
            shared_root = documents.get("xl/sharedStrings.xml")
            shared = ["".join(n.text or "" for n in item.iter(f"{{{NS}}}t"))
                      for item in shared_root] if shared_root is not None else []
            grid = []
            sheet_data = sheet.find(f"{{{NS}}}sheetData")
            if sheet_data is None:
                raise ValueError("В XLSX отсутствуют строки")
            for row in sheet_data:
                if len(grid) >= MAX_ROWS + 1:
                    raise ValueError("Допускается не более 100 строк")
                cells = {}
                for ordinal, cell in enumerate(row):
                    if cell.find(f"{{{NS}}}f") is not None:
                        raise ValueError("Формулы при импорте XLSX не поддерживаются")
                    reference = cell.get("r", "")
                    if reference:
                        match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]*)", reference)
                        if not match:
                            raise ValueError("Некорректный адрес ячейки XLSX")
                        col = 0
                        for char in match[1]:
                            col = col * 26 + ord(char) - 64
                        col -= 1
                    else:
                        col = ordinal
                    if col >= 16384 or col in cells:
                        raise ValueError("Некорректный столбец XLSX")
                    kind = cell.get("t", "n")
                    value = cell.findtext(f"{{{NS}}}v", "")
                    if kind == "inlineStr":
                        value = "".join(n.text or "" for n in cell.iter(f"{{{NS}}}t"))
                    elif kind == "s":
                        if not re.fullmatch(r"[0-9]+", value) or int(value) >= len(shared):
                            raise ValueError("Некорректная общая строка XLSX")
                        value = shared[int(value)]
                    elif kind not in ("n", "str", "b"):
                        raise ValueError("Неподдерживаемый тип ячейки XLSX")
                    cells[col] = _excel_text(value) if kind in ("inlineStr", "s", "str") else value
                grid.append(cells)
            if not grid:
                raise ValueError("В XLSX отсутствует заголовок")
            columns = {}
            for index, value in grid[0].items():
                if value in INPUT_FIELDS:
                    if value in columns:
                        raise ValueError("Повторный столбец в XLSX")
                    columns[value] = index
            if set(columns) != set(INPUT_FIELDS):
                raise ValueError("XLSX должен содержать столбцы id,text,keywords,locked,type")
            output = []
            for cells in grid[1:]:
                row = {field: cells.get(columns[field], "") for field in INPUT_FIELDS}
                if not any(row.values()):
                    continue
                for field in ("keywords", "locked"):
                    row[field] = _list_cell(row[field])
                output.append(row)
            return output
    except (zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError) as exc:
        raise ValueError("Некорректный архив XLSX") from exc


def _validated_results(results: object) -> list[dict]:
    if not isinstance(results, list) or not 1 <= len(results) <= MAX_ROWS:
        raise ValueError("Нужен список от 1 до 100 результатов")
    for row in results:
        if not isinstance(row, dict) or any(field not in row for field in REQUIRED_FIELDS):
            raise ValueError("Некорректный результат для экспорта")
        if not isinstance(row["id"], (str, int)) or isinstance(row["id"], bool):
            raise ValueError("Некорректный id результата")
        for field in ("original", "clean_text", "status", "diff"):
            if not isinstance(row[field], str):
                raise ValueError(f"{field} должен быть строкой")
        if row["status"] not in ("rejected", "review_required", "fixed", "unchanged"):
            raise ValueError("Некорректный статус результата")
        if not isinstance(row["keys_ok"], bool) or not isinstance(row["edits"], list):
            raise ValueError("Некорректные поля результата")
        for field in ("missing_keywords", "errors"):
            if not isinstance(row[field], list) or not all(isinstance(v, str) for v in row[field]):
                raise ValueError(f"{field} должен быть списком строк")
        for field, default in EXTRA_DEFAULTS.items():
            if field in row and not isinstance(row[field], type(default)):
                raise ValueError(f"Некорректное поле {field}")
    try:
        encoded = json.dumps(results, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise ValueError("Результаты не могут быть экспортированы в JSON") from exc
    if len(encoded) > MAX_UNPACKED:
        raise ValueError("Экспорт превышает лимит 5 МБ")
    return results


def _string(value: object) -> str:
    result = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
    if _BAD_XML.search(result) or len(result.encode("utf-16-le")) // 2 > 32767:
        raise ValueError("Ячейка XLSX содержит недопустимые символы или превышает 32767 символов")
    return _EXCEL_ESCAPE.sub(lambda match: "_x005F_" + match[0][1:], result)


def _pack(files: dict[str, bytes]) -> bytes:
    if sum(map(len, files.values())) > MAX_UNPACKED:
        raise ValueError("Экспорт превышает лимит 5 МБ")
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return target.getvalue()


def export_xlsx(results: list[dict]) -> bytes:
    """Export reviewed results as text-only cells with lossless line endings."""
    _validated_results(results)
    root = ET.Element("worksheet", xmlns=NS)
    views = ET.SubElement(root, "sheetViews")
    view = ET.SubElement(views, "sheetView", workbookViewId="0")
    ET.SubElement(view, "pane", ySplit="1", topLeftCell="A2", activePane="bottomLeft", state="frozen")
    cols = ET.SubElement(root, "cols")
    for index, width in enumerate((22, 60, 60, 22, 50, 60, 35, 12, 40, 50, 50, 18, 22), 1):
        ET.SubElement(cols, "col", min=str(index), max=str(index), width=str(width), customWidth="1")
    data = ET.SubElement(root, "sheetData")
    for number, values in enumerate([FIELDS] + [[row.get(f, EXTRA_DEFAULTS.get(f)) for f in FIELDS] for row in results], 1):
        row = ET.SubElement(data, "row", r=str(number))
        for index, value in enumerate(values):
            cell = ET.SubElement(row, "c", r=f"{chr(65 + index)}{number}", t="inlineStr", s="1" if number == 1 else "0")
            inline = ET.SubElement(cell, "is")
            ET.SubElement(inline, "t", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"}).text = _string(value)
    ET.SubElement(root, "autoFilter", ref=f"A1:M{len(results) + 1}")
    sheet_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True).replace(b"\r", b"&#13;")
    return _pack({
        "[Content_Types].xml": b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'.encode(),
        "xl/workbook.xml": f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets><sheet name="Results" sheetId="1" r:id="rId1"/></sheets></workbook>'.encode(),
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{REL}/styles" Target="styles.xml"/></Relationships>'.encode(),
        "xl/styles.xml": f'<styleSheet xmlns="{NS}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf numFmtId="49" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs></styleSheet>'.encode(),
        "xl/worksheets/sheet1.xml": sheet_xml,
    })


def export_zip(results: list[dict]) -> bytes:
    """Export UTF-8 clean text, diffs and a JSON manifest under numbered paths."""
    _validated_results(results)
    files = {}
    manifest = []
    for index, row in enumerate(results, 1):
        name = f"{index:03d}"
        text_path, diff_path = f"texts/{name}.txt", f"diffs/{name}.diff"
        files[text_path] = row["clean_text"].encode("utf-8")
        files[diff_path] = row["diff"].encode("utf-8")
        manifest.append({**row, "text_file": text_path, "diff_file": diff_path})
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    return _pack(files)
