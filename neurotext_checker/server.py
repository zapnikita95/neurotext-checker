from __future__ import annotations

import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .engine import analyze_text, get_rule_sets, save_custom_rules
from .landing_brief import parse_kind
from .quality import run_quality


WEB_ROOT = Path(__file__).resolve().parent / "web"
MAX_BODY = 2_000_000


class Handler(BaseHTTPRequestHandler):
    server_version = "NeurotextChecker/0.1"

    def _json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_BODY:
            raise ValueError("invalid body size")
        value = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("JSON object required")
        return value

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/health":
            self._json({"ok": True})
            return
        if path == "/api/rules":
            try:
                language = parse_qs(urlparse(self.path).query).get("language", ["ru"])[0]
                self._json(get_rule_sets(language=language))
            except ValueError as exc:
                self._json({"error": str(exc)}, 400)
            return
        if path.startswith("/static/"):
            relative = path.removeprefix("/static/")
        else:
            relative = "index.html" if path in ("", "/") else path.lstrip("/")
        candidate = (WEB_ROOT / relative).resolve()
        if not candidate.is_relative_to(WEB_ROOT.resolve()) or not candidate.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mimetypes.guess_type(candidate.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path != "/api/analyze" and not path.startswith("/api/quality/"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            payload = self._read_json()
            if path.startswith("/api/quality/"):
                self._json(run_quality(path.removeprefix("/api/quality/"), payload))
                return
            text = payload.get("text")
            if payload.get("document") is None and (not isinstance(text, str) or not text.strip()):
                raise ValueError("text is empty")
            kind = parse_kind(payload.get("kind", "article"))
            self._json(analyze_text(text, kind=kind, document=payload.get("document"), language=payload.get("language", "auto")).as_dict())
        except (ValueError, OverflowError, json.JSONDecodeError) as exc:
            self._json({"error": str(exc)}, 400)

    def do_PUT(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/api/rules":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            payload = self._read_json()
            values = payload.get("rules", [])
            if not isinstance(values, list):
                raise ValueError("rules must be a list")
            language = payload.get("language", "ru")
            destination = save_custom_rules(values, language=language)
            self._json({**get_rule_sets(language=language), "saved_to": str(destination)})
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            self._json({"error": str(exc)}, 400)

    def log_message(self, format: str, *args: object) -> None:
        print(f"[web] {self.address_string()} {format % args}")


def serve(host: str = "127.0.0.1", port: int = 8766) -> None:
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Нейротекст-проверяльщик: http://{host}:{port}")
    print("Ctrl+C — остановить")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
