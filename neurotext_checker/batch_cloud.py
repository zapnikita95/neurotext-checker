"""Authenticated cloud batch routes, mounted behind the existing service guard."""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
from pathlib import Path
import threading
from uuid import UUID

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from .batch_app import MAX_ROWS, WEB_ROOT, import_csv, validate_results, validate_rows

MAX_BODY = 700_000


def _mounted_data(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    if directory.is_mount():
        return True
    # Linux bind mounts on the same device can be missed by os.path.ismount.
    try:
        return any(len(parts := line.split()) > 4 and parts[4] == "/data"
                   for line in Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines())
    except OSError:
        return False


class BatchCloud:
    def __init__(self, db_path=None):
        self.db_path = Path(db_path) if db_path is not None else None
        self._jobs = None
        self._lock = threading.Lock()
        self.app = Starlette(routes=[
            Route("/", self.homepage), Route("/app.js", self.script), Route("/style.css", self.styles),
            Route("/api/status", self.status), Route("/api/jobs", self.jobs, methods=["GET", "POST"]),
            Route("/api/jobs/{job_id:uuid}", self.job, methods=["GET", "DELETE"]),
            Route("/api/import", self.import_file, methods=["POST"]),
            Route("/api/export", self.export_file, methods=["POST"]),
        ])

    def queue(self):
        with self._lock:
            if self._jobs is None:
                from .batch_jobs import BatchJobs, default_db_path
                if os.environ.get("RAILWAY_ENVIRONMENT_ID"):
                    directory = Path("/data")
                    if not _mounted_data(directory):
                        raise RuntimeError("persistent batch volume unavailable")
                    path = directory / "batch-jobs.sqlite3"
                else:
                    path = self.db_path if self.db_path is not None else default_db_path()
                self._jobs = BatchJobs(path)
            return self._jobs

    def close(self):
        with self._lock:
            if self._jobs is not None:
                self._jobs.close()
                self._jobs = None

    async def submit(self, rows):
        rows = validate_rows(rows)
        if len(json.dumps({"rows": rows}, ensure_ascii=False).encode("utf-8")) > MAX_BODY:
            raise ValueError("batch exceeds request limit")
        job_id = await asyncio.to_thread(lambda: self.queue().submit(rows))
        return {"id": job_id, "status": "queued", "storage": "server", "retention_hours": 24, "model_calls": 0}

    async def poll(self, job_id):
        try:
            job_id = str(UUID(str(job_id)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("invalid job ID") from None
        result = await asyncio.to_thread(lambda: self.queue().poll(job_id))
        if result is not None:
            result["storage"] = "server"
        return result

    async def _payload(self, request):
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return None, JSONResponse({"error": "application/json required"}, status_code=415)
        raw = await request.body()
        if len(raw) > MAX_BODY:
            return None, JSONResponse({"error": "request body too large"}, status_code=413)
        try:
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError()
            return value, None
        except (ValueError, UnicodeError, RecursionError):
            return None, JSONResponse({"error": "JSON object required"}, status_code=400)

    @staticmethod
    def unavailable():
        return JSONResponse({"error": "batch service unavailable"}, status_code=503)

    @staticmethod
    def invalid():
        return JSONResponse({"error": "Некорректный запрос. Проверьте формат и обязательные поля."}, status_code=400)

    async def homepage(self, request):
        return FileResponse(WEB_ROOT / "index.html", headers={"Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"})

    async def script(self, request):
        return FileResponse(WEB_ROOT / "app.js", media_type="text/javascript")

    async def styles(self, request):
        return FileResponse(WEB_ROOT / "style.css", media_type="text/css")

    async def status(self, request):
        try:
            await asyncio.to_thread(self.queue)
            return JSONResponse({"mode": "local_rules", "llm_available": False, "storage": "server", "retention_hours": 24,
                                 "max_rows": MAX_ROWS, "max_body_bytes": MAX_BODY})
        except Exception:
            return self.unavailable()

    async def jobs(self, request):
        try:
            if request.method == "GET":
                jobs = await asyncio.to_thread(lambda: self.queue().list_jobs())
                for job in jobs:
                    job["storage"] = "server"
                return JSONResponse({"jobs": jobs})
            payload, error = await self._payload(request)
            if error is not None:
                return error
            return JSONResponse(await self.submit(payload.get("rows")), status_code=202)
        except (ValueError, UnicodeError, RecursionError):
            return self.invalid()
        except Exception:
            return self.unavailable()

    async def job(self, request):
        try:
            job_id = str(request.path_params["job_id"])
            if request.method == "DELETE":
                try:
                    deleted = await asyncio.to_thread(lambda: self.queue().delete(job_id))
                except ValueError:
                    return JSONResponse({"error": "Дождитесь завершения задания перед удалением."}, status_code=409)
                return JSONResponse({"deleted": deleted}, status_code=200 if deleted else 404)
            result = await self.poll(job_id)
            return JSONResponse(result or {"error": "Задание не найдено или удалено."}, status_code=200 if result else 404)
        except Exception:
            return self.unavailable()

    async def import_file(self, request):
        try:
            payload, error = await self._payload(request)
            if error is not None:
                return error
            if payload.get("format") == "xlsx":
                from .batch_formats import import_xlsx
                encoded = payload.get("base64")
                if not isinstance(encoded, str):
                    raise ValueError()
                source = base64.b64decode(encoded, validate=True)
                rows = await asyncio.to_thread(import_xlsx, source)
            else:
                if not isinstance(payload.get("csv"), str):
                    raise ValueError()
                rows = await asyncio.to_thread(import_csv, payload["csv"])
            return JSONResponse({"rows": validate_rows(rows)})
        except (ValueError, UnicodeError, RecursionError, binascii.Error):
            return self.invalid()
        except Exception:
            return self.unavailable()

    async def export_file(self, request):
        try:
            payload, error = await self._payload(request)
            if error is not None:
                return error
            from .batch_formats import export_xlsx, export_zip
            if "job_id" in payload:
                if not isinstance(payload["job_id"], str):
                    raise ValueError()
                job = await self.poll(payload["job_id"])
                if job is None:
                    return JSONResponse({"error": "Задание не найдено или удалено."}, status_code=404)
                if job.get("status") != "completed":
                    return JSONResponse({"error": "Дождитесь завершения задания перед экспортом."}, status_code=409)
                results = validate_results(job.get("results"))
            else:
                results = validate_results(payload.get("results"))
            if payload.get("format") == "xlsx":
                content = await asyncio.to_thread(export_xlsx, results)
                media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            elif payload.get("format") == "zip":
                content = await asyncio.to_thread(export_zip, results)
                media_type = "application/zip"
            else:
                raise ValueError()
            if not isinstance(content, bytes) or len(content) > 16 * MAX_BODY:
                raise ValueError()
            return Response(content, media_type=media_type)
        except (ValueError, UnicodeError, RecursionError):
            return self.invalid()
        except Exception:
            return self.unavailable()
