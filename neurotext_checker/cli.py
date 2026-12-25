from __future__ import annotations

import argparse
import dataclasses
import html
import json
import sys
from pathlib import Path
from typing import Sequence

from .engine import Report, analyze_text, discover_paths
from .landing_brief import parse_kind
from .audience_review import admit_reader_verdict, review_narrative

_BINARY_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".docx", ".doc", ".pdf", ".pptx", ".ppt"}


def read_text_source(path: Path) -> str:
    """Load a UTF-8 text artifact. Refuse Office binaries with a clear next step."""
    suffix = path.suffix.lower()
    if suffix in _BINARY_SUFFIXES:
        raise ValueError(
            f"{path}: бинарный формат {suffix}. Извлеките видимый текст в UTF-8 .md/.txt "
            "и передайте его в checker/MCP analyze_text — не читайте Excel как UTF-8."
        )
    return path.read_text(encoding="utf-8")


def _render_briefing(report: Report) -> list[str]:
    briefing = report.stranger_briefing
    if briefing is None:
        return []
    payload = briefing.as_dict() if hasattr(briefing, "as_dict") else briefing
    if not isinstance(payload, dict):
        return []
    kind_label = {"landing": "лендинг", "presentation": "презентация"}.get(str(payload.get("kind")), str(payload.get("kind")))
    lines = [
        f"  Понятность для новичка ({kind_label})",
        f"  Вопрос: {payload.get('question')}",
        f"  Ответ: {payload.get('answer')}",
    ]
    for gap in payload.get("gaps") or []:
        if not isinstance(gap, dict):
            continue
        lines.append(f"    • [{gap.get('id')}] «{gap.get('fragment')}»")
    return lines


def render_text(reports: Sequence[Report]) -> str:
    chunks: list[str] = []
    for report in reports:
        chunks.append(f"{report.source}: нейрослоп {report.risk_percent}% — {report.label}")
        chunks.append(f"  покрытие замечаниями {report.coverage_percent}% · {report.analyzed_words} слов · {len(report.findings)} замечаний")
        chunks.extend(_render_briefing(report))
        if report.editorial_review:
            editorial = report.editorial_review
            chunks.append("  Смысловая редактура (отдельно от стилевого риска)")
            for check in editorial["criteria"]:
                chunks.append(f"    [{check['status']}] {check['label']}: {check['question']}")
                for issue in check["issues"]:
                    chunks.append(f"      «{issue['fragment']}»: {issue['question']}")
                for span in check["evidence"][:1]:
                    chunks.append(f"      Возможная опора: «{span['fragment']}»")
            if editorial["case_profile"]:
                chunks.append("  Структура кейса")
                for check in editorial["case_profile"]:
                    chunks.append(f"    [{check['status']}] {check['label']}: {check['question']}")
            chunks.append("  " + editorial["limitations"])
        if report.audience_review is not None:
            review = report.audience_review
            chunks.append(f"  Отдельный разбор понятности: {review.audience}")
            if review.reader_verdict is not None:
                verdict = review.reader_verdict
                chunks.append(f"  Внешняя редакторская оценка ({verdict['reviewer']}): {verdict['verdict']} — {verdict['summary']}")
                for finding in verdict['findings']:
                    chunks.append(f"    «{finding['fragment']}»: {finding['explanation']} Правка: {finding['suggestion']}")
            for gap in review.gaps:
                chunks.append(f"    [{gap.id}] «{gap.fragment}»\n    Вопрос: {gap.question}\n    Почему: {gap.explanation}\n    Правка: {gap.suggestion}")
            chunks.append("  Ручная проверка: " + " ".join(review.manual_questions))
            chunks.append("  " + review.limitations)
        for finding in sorted(report.findings, key=lambda item: (-item.weight, item.start)):
            chunks.append(
                f"  {(finding.role + chr(32) + finding.block_id) if finding.block_id else chr(32)} L{finding.line}:{finding.column} [{finding.category}; {finding.weight:g}] «{finding.fragment}»\n"
                f"    Почему: {finding.explanation}\n    Правка: {finding.suggestion}"
            )
        chunks.append(f"  {report.disclaimer}")
    return "\n".join(chunks)


def _highlight(text: str, report: Report) -> str:
    selected = []
    cursor = -1
    for finding in sorted(report.findings, key=lambda item: (item.start, -item.weight, item.end)):
        if finding.start >= cursor:
            selected.append(finding)
            cursor = finding.end
    output: list[str] = []
    cursor = 0
    for index, finding in enumerate(selected, 1):
        output.append(html.escape(text[cursor:finding.start]))
        output.append(f'<mark id="f-{index}" title="{html.escape(finding.explanation, quote=True)}">{html.escape(text[finding.start:finding.end])}</mark>')
        cursor = finding.end
    output.append(html.escape(text[cursor:]))
    return "".join(output)


def render_html(reports: Sequence[Report], sources: dict[str, str]) -> str:
    sections = []
    for report in reports:
        items = "".join(
            f"<li><b>{html.escape(value.category)}</b> · {html.escape((value.role + chr(32) + value.block_id) if value.block_id else chr(32))} · L{value.line}:{value.column}<br>«{html.escape(value.fragment)}»<small>{html.escape(value.explanation)} Правка: {html.escape(value.suggestion)}</small></li>"
            for value in report.findings
        ) or "<li>Замечаний нет.</li>"
        briefing_html = ""
        if report.audience_review is not None:
            review = report.audience_review
            briefing_html += "<aside><h3>Понятность для незнакомого зрителя</h3><ul>" + "".join(
                f"<li><b>{html.escape(gap.id)}</b>: «{html.escape(gap.fragment)}»<br>{html.escape(gap.question)}<small>{html.escape(gap.explanation)} {html.escape(gap.suggestion)}</small></li>"
                for gap in review.gaps) + "</ul><p>" + html.escape(review.limitations) + "</p><ol>" + "".join(
                f"<li>{html.escape(question)}</li>" for question in review.manual_questions) + "</ol></aside>"
            if review.reader_verdict is not None:
                verdict = review.reader_verdict
                briefing_html += f"<aside><h3>Внешняя редакторская оценка: {html.escape(verdict['reviewer'])}</h3><p>{html.escape(verdict['verdict'])}: {html.escape(verdict['summary'])}</p><ul>" + "".join(
                    f"<li>«{html.escape(f['fragment'])}»: {html.escape(f['explanation'])} {html.escape(f['suggestion'])}</li>" for f in verdict['findings']) + "</ul></aside>"
        briefing = report.stranger_briefing
        payload = briefing.as_dict() if briefing is not None and hasattr(briefing, "as_dict") else None
        if isinstance(payload, dict):
            briefing_html += (
                f"<aside class=briefing data-verdict='{html.escape(str(payload.get('verdict', '')))}'>"
                f"<p><b>{html.escape(str(payload.get('question', '')))}</b></p>"
                f"<p>{html.escape(str(payload.get('answer', '')))}</p></aside>"
            )
        if report.editorial_review:
            editorial = report.editorial_review
            checks = list(editorial["criteria"]) + list(editorial["case_profile"] or [])
            briefing_html += "<aside><h3>Смысловая редактура</h3><ul>" + "".join(
                f"<li><b>{html.escape(check['label'])}</b> ({html.escape(check['status'])})<br>{html.escape(check['question'])}" +
                "".join(f"<small>«{html.escape(issue['fragment'])}»: {html.escape(issue['question'])}</small>" for issue in check.get("issues", [])) +
                "".join(f"<small>Возможная опора: «{html.escape(span['fragment'])}»</small>" for span in check.get("evidence", [])[:1]) + "</li>"
                for check in checks) + "</ul><p>" + html.escape(editorial["limitations"]) + "</p></aside>"
        sections.append(
            f"<section><h2>{html.escape(report.source)}</h2><strong class=score>{report.risk_percent}%</strong>"
            f"<p>{html.escape(report.label)} · покрытие {report.coverage_percent}%</p>{briefing_html}"
            f"<div class=grid><ol>{items}</ol>"
            f"<pre>{_highlight(sources[report.source], report)}</pre></div></section>"
        )
    return """<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width"><title>Нейрослоп — отчёт</title>
<style>body{font:16px/1.5 system-ui;background:#f3efe5;color:#171713;margin:0}main{max-width:1400px;margin:auto;padding:30px}section{background:#fff;border:1px solid #d8d1c2;border-radius:18px;padding:22px;margin:20px 0}.score{font-size:50px;color:#e6502e}.grid{display:grid;grid-template-columns:minmax(300px,.8fr) minmax(0,1.2fr);gap:24px}li{margin:0 0 14px}small{display:block;color:#68645a}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#181814;color:#f9f5eb;padding:20px;border-radius:12px;max-height:75vh;overflow:auto}mark{background:#ff7651;color:#111}@media(max-width:800px){.grid{grid-template-columns:1fr}main{padding:10px}}</style><main><h1>Проверка нейрослопа</h1>""" + "".join(sections) + "</main></html>"


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(description="Локальная объяснимая проверка русского текста на нейроклише.")
    value.add_argument("paths", nargs="*", help="Файлы/каталоги .md, .txt, .html. Без путей — stdin.")
    value.add_argument("--format", choices=("text", "json", "html"), default="text")
    value.add_argument("--output")
    value.add_argument("--quality", choices=("audience", "compare", "corpus"), help="JSON request for audience, revision or corpus quality analysis; JSON result.")
    value.add_argument("--structured", action="store_true", help="JSON document with labelled title/subheading/body blocks and optional UI controls.")
    value.add_argument("--audience-review", action="store_true", help="Отдельные кандидаты разрыва контекста для зрителя, незнакомого с темой; требуется ручная проверка.")
    value.add_argument("--audience-verdict", help="JSON внешней редакторской оценки, привязанный к SHA256 точных байтов единственного исходника; включает --audience-review.")
    value.add_argument("--fail-if-audience-gaps", action="store_true", help="Код 2 при кандидатах разрыва контекста; включает --audience-review.")
    value.add_argument("--kind", choices=("article", "publication", "case_study", "landing", "presentation"), default="article",
                       help="article/publication — редактура; case_study — редакционный кейс; landing/presentation — также понятность первого экрана.")
    value.add_argument("--fail-above", type=int, metavar="PERCENT")
    value.add_argument("--fail-if-lost", action="store_true",
                       help="Код 2, если для лендинга/презентации ответ новичка — «нет».")
    value.add_argument("--serve", action="store_true", help="Запустить локальный веб-интерфейс.")
    value.add_argument("--host", default="127.0.0.1")
    value.add_argument("--port", type=int, default=8766)
    return value


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    if args.serve:
        from .server import serve
        serve(args.host, args.port)
        return 0
    if args.quality:
        from .quality import run_quality
        try:
            if len(args.paths) > 1 or args.structured or args.audience_review or args.audience_verdict or args.fail_if_audience_gaps or args.fail_if_lost or args.fail_above is not None:
                raise ValueError("--quality takes a single JSON file or stdin and no other analysis flags")
            raw = Path(args.paths[0]).read_text(encoding="utf-8-sig") if args.paths else sys.stdin.read()
            rendered = json.dumps(run_quality(args.quality, json.loads(raw)), ensure_ascii=False, indent=2)
            if args.output:
                Path(args.output).write_text(rendered, encoding="utf-8")
            else:
                print(rendered)
            return 0
        except (OSError, UnicodeError, ValueError, OverflowError) as exc:
            print(f"neurotext-checker: {exc}", file=sys.stderr)
            return 1
    try:
        paths = discover_paths(args.paths) if args.paths else []
        sources = {str(path): read_text_source(path) for path in paths}
        if not paths:
            sources = {"<stdin>": sys.stdin.read()}
        kind = parse_kind(args.kind)
        if args.structured:
            if args.audience_review or args.fail_if_audience_gaps or args.audience_verdict:
                raise ValueError("structured input and audience review require separate runs")
            reports = [analyze_text(source=source, kind=kind, document=json.loads(text)) for source, text in sources.items()]
            sources = {report.source: report.structure["text"] for report in reports}
        else:
            reports = [analyze_text(text, source, kind=kind) for source, text in sources.items()]
        if args.audience_review or args.fail_if_audience_gaps or args.audience_verdict:
            reports = [dataclasses.replace(report, audience_review=review_narrative(sources[report.source])) for report in reports]
        if args.audience_verdict:
            if len(reports) != 1:
                raise ValueError("--audience-verdict requires exactly one source")
            source_bytes = paths[0].read_bytes() if paths else sources["<stdin>"].encode("utf-8")
            verdict = json.loads(Path(args.audience_verdict).read_text(encoding="utf-8"))
            reports[0] = dataclasses.replace(reports[0], audience_review=admit_reader_verdict(reports[0].audience_review, verdict, source_bytes))
    except (OSError, UnicodeError, ValueError, OverflowError, json.JSONDecodeError) as exc:
        print(f"neurotext-checker: {exc}", file=sys.stderr)
        return 1
    if args.format == "json":
        rendered = json.dumps([report.as_dict() for report in reports], ensure_ascii=False, indent=2)
    elif args.format == "html":
        rendered = render_html(reports, sources)
    else:
        rendered = render_text(reports)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
        print(f"Отчёт записан: {args.output}")
    else:
        print(rendered)
    if args.fail_above is not None and any(report.risk_percent >= args.fail_above for report in reports):
        return 2
    if args.fail_if_audience_gaps and any(report.audience_review.gaps or
                                         (report.audience_review.reader_verdict is not None and report.audience_review.reader_verdict['verdict'] == 'needs_revision') for report in reports):
        return 2
    if args.fail_if_lost:
        for report in reports:
            briefing = report.stranger_briefing
            payload = briefing.as_dict() if briefing is not None and hasattr(briefing, "as_dict") else None
            if isinstance(payload, dict) and payload.get("verdict") == "нет":
                return 2
    return 0
