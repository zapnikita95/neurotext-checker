"""Separate localhost-only batch editing application with local job history."""
from __future__ import annotations

import argparse
import base64
import binascii
import csv
import io
import json
import os
import re
import threading
from uuid import UUID
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .batch_editor import TEXT_TYPES

MAX_BODY = 1024 * 1024
MAX_ROWS = 100
WEB_ROOT = Path(__file__).with_name("batch_web")
JOB_PATH = re.compile(r"^/api/jobs/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$")


def validate_results(results: object) -> list[dict]:
    if not isinstance(results, list) or not 1 <= len(results) <= MAX_ROWS:
        raise ValueError("Нужен список от 1 до 100 результатов")
    for result in results:
        if not isinstance(result, dict) or not isinstance(result.get("original"), str) or not isinstance(result.get("clean_text"), str):
            raise ValueError("В результате нужны original и clean_text")
        if result.get("status") not in ("fixed", "unchanged", "review_required", "rejected"):
            raise ValueError("Неизвестный статус результата")
        if not isinstance(result.get("id"), (str, int)) or isinstance(result.get("id"), bool):
            raise ValueError("В результате нужен id")
    return results


def _list_cell(value: str) -> list[str]:
    if not value.strip():
        return []
    if value.lstrip().startswith("["):
        result = json.loads(value)
        if not isinstance(result, list) or not all(isinstance(item, str) for item in result):
            raise ValueError("keywords и locked должны содержать список строк")
        return result
    return [part.strip() for part in value.split("|") if part.strip()]


def import_csv(source: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(source.lstrip("\ufeff"), newline=""))
    required = {"id", "text", "keywords", "locked", "type"}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValueError("CSV должен содержать столбцы id,text,keywords,locked,type")
    rows = []
    for row in reader:
        if len(rows) >= MAX_ROWS:
            raise ValueError("Допускается не более 100 строк")
        if None in row or any(value is None for value in row.values()):
            raise ValueError("В CSV неверное количество столбцов")
        rows.append({"id": row["id"], "text": row["text"],
                     "keywords": _list_cell(row["keywords"]),
                     "locked": _list_cell(row["locked"]), "type": row["type"]})
    return rows


def validate_rows(rows: object) -> list[dict]:
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("Нужен список от 1 до 100 строк")
    ids = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Каждая строка должна быть объектом")
        if not isinstance(row.get("id"), (str, int)) or isinstance(row.get("id"), bool):
            raise ValueError("У каждой строки должен быть id")
        key = str(row["id"])
        if not key or key in ids:
            raise ValueError("id должен быть непустым и уникальным")
        ids.add(key)
        if not isinstance(row.get("text"), str) or not row["text"].strip():
            raise ValueError("У каждой строки должен быть непустой text")
        for field in ("keywords", "locked"):
            value = row.get(field)
            if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
                raise ValueError(f"{field} должен быть списком непустых строк")
        if row.get("type") not in TEXT_TYPES:
            raise ValueError("type должен быть card, seo, post или presentation")
        if "proposed_edits" in row and not isinstance(row["proposed_edits"], list):
            raise ValueError("proposed_edits должен быть списком")
    return rows


class BatchHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Request bodies are never logged. Job history is stored locally for 24h.

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def _allowed(self) -> bool:
        port = self.server.server_address[1]
        host = self.headers.get("Host", "")
        if self.headers.get_all("Host") != [host] or host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            self._json(403, {"error": "Доступ разрешён только с локального адреса"})
            return False
        origin = self.headers.get("Origin")
        if origin is not None and (self.headers.get_all("Origin") != [origin] or origin != f"http://{host}"):
            self._json(403, {"error": "Запрос должен приходить с той же локальной страницы"})
            return False
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            self._json(403, {"error": "Межсайтовые запросы запрещены"})
            return False
        return True

    def _send(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict):
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if not self._allowed():
            return
        if self.path == "/api/jobs":
            self._json(200, {"jobs": self.server.jobs().list_jobs()})
            return
        match = JOB_PATH.fullmatch(self.path)
        if match:
            job = self.server.jobs().poll(match[1])
            self._json(200 if job else 404, job or {"error": "Задание не найдено или удалено"})
            return
        if self.path == "/api/status":
            self._json(200, {"mode": "local_rules", "llm_available": False, "retention_hours": 24, "max_rows": MAX_ROWS, "max_body_bytes": MAX_BODY})
            return
        assets = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
        asset = assets.get(self.path)
        if asset is None:
            self._json(404, {"error": "Страница не найдена"})
            return
        self._send(200, (WEB_ROOT / asset[0]).read_bytes(), asset[1] + "; charset=utf-8")

    def do_POST(self):
        if not self._allowed():
            return
        if self.path not in ("/api/batch", "/api/import", "/api/jobs", "/api/export"):
            self._json(404, {"error": "Маршрут не найден"})
            return
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length") or []) != 1:
            self._json(400, {"error": "Нужен Content-Length"})
            return
        try:
            length = int(self.headers["Content-Length"])
        except (ValueError, TypeError):
            self._json(400, {"error": "Некорректный Content-Length"})
            return
        if not 0 < length <= MAX_BODY:
            self._json(413, {"error": "Размер запроса должен быть не более 1 МБ"})
            return
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "Нужен application/json"})
            return
        try:
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Неполный запрос")
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Нужен JSON-объект")
            if self.path == "/api/import":
                if payload.get("format") == "xlsx":
                    from .batch_formats import import_xlsx
                    encoded = payload.get("base64")
                    if not isinstance(encoded, str):
                        raise ValueError("Нужен XLSX в поле base64")
                    try:
                        source = base64.b64decode(encoded, validate=True)
                    except (ValueError, binascii.Error):
                        raise ValueError("Некорректный base64") from None
                    rows = import_xlsx(source)
                else:
                    source = payload.get("csv")
                    if not isinstance(source, str):
                        raise ValueError("Нужен текст CSV в поле csv")
                    rows = import_csv(source)
                self._json(200, {"rows": validate_rows(rows)})
            elif self.path == "/api/jobs":
                rows = validate_rows(payload.get("rows"))
                self._json(202, {"id": self.server.jobs().submit(rows), "status": "queued"})
            elif self.path == "/api/export":
                from .batch_formats import export_xlsx, export_zip
                if "job_id" in payload:
                    if not isinstance(payload["job_id"], str):
                        raise ValueError("Некорректный ID задания")
                    try:
                        job_id = str(UUID(payload["job_id"]))
                    except ValueError:
                        raise ValueError("Некорректный ID задания") from None
                    job = self.server.jobs().poll(job_id)
                    if job is None:
                        self._json(404, {"error": "Задание не найдено или удалено"})
                        return
                    if job.get("status") != "completed":
                        self._json(409, {"error": "Дождитесь завершения задания перед экспортом"})
                        return
                    results = validate_results(job.get("results"))
                else:
                    results = validate_results(payload.get("results"))
                format_name = payload.get("format")
                if format_name == "xlsx":
                    output, content_type = export_xlsx(results), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                elif format_name == "zip":
                    output, content_type = export_zip(results), "application/zip"
                else:
                    raise ValueError("Формат экспорта должен быть xlsx или zip")
                if not isinstance(output, bytes) or len(output) > 16 * MAX_BODY:
                    raise ValueError("Экспорт превышает допустимый размер")
                self._send(200, output, content_type)
            else:
                rows = validate_rows(payload.get("rows"))
                from .batch_editor import edit_batch
                self._json(200, {"results": edit_batch(rows)})
        except (ValueError, UnicodeError, csv.Error) as exc:
            self._json(400, {"error": str(exc)})
        except (TimeoutError, OSError):
            self.close_connection = True
        except Exception:
            self._json(500, {"error": "Не удалось обработать запрос."})

    def do_DELETE(self):
        if not self._allowed():
            return
        match = JOB_PATH.fullmatch(self.path)
        if not match:
            self._json(404, {"error": "Задание не найдено"})
            return
        try:
            deleted = self.server.jobs().delete(match[1])
        except ValueError:
            self._json(409, {"error": "Дождитесь завершения задания, затем удалите его из истории"})
            return
        self._json(200 if deleted else 404, {"deleted": bool(deleted)})


class BatchServer(ThreadingHTTPServer):
    def __init__(self, address, handler, db_path):
        super().__init__(address, handler)
        self.db_path = Path(db_path)
        self._jobs = None
        self._jobs_lock = threading.Lock()

    def jobs(self):
        with self._jobs_lock:
            if self._jobs is None:
                from .batch_jobs import BatchJobs
                self._jobs = BatchJobs(self.db_path)
            return self._jobs

    def server_close(self):
        super().server_close()
        if self._jobs is not None:
            self._jobs.close()


def make_server(port: int = 8767, db_path=None) -> BatchServer:
    if db_path is None:
        db_path = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "NeurotextChecker" / "batch-jobs.sqlite3"
    return BatchServer(("127.0.0.1", port), BatchHandler, db_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--db", type=Path, help="Путь к локальной SQLite-истории (хранение 24 часа)")
    args = parser.parse_args()
    with make_server(args.port, args.db) as server:
        print(f"Пакетный редактор: http://127.0.0.1:{server.server_address[1]}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
