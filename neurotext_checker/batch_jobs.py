"""Durable, local-only batch queue. No network/model calls or paid work.

Inputs and results live in SQLite for at most 24 hours (cleanup on access and
in the worker). A job's results are editorial drafts, not publication approval.
"""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid

from .batch_editor import MAX_BATCH_CHARS, MAX_ROWS, _metadata_chars, edit_batch

_LIVE_OWNERS: set[str] = set()
_OWNERS_LOCK = threading.Lock()


def default_db_path() -> Path:
    return Path.home() / ".neurotext-checker" / "batch-jobs.sqlite3"


def _serialize_rows(rows: list[dict]) -> str:
    # Match the editor's envelope contract; individual invalid rows are returned
    # as rejected results by the worker rather than rejecting the whole job.
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError("batch must be a list of at most 100 rows")
    if sum(len(r["text"]) for r in rows if isinstance(r, dict) and isinstance(r.get("text"), str)) > MAX_BATCH_CHARS:
        raise ValueError("batch exceeds 300000 text characters")
    if sum(_metadata_chars(r) for r in rows) > MAX_BATCH_CHARS:
        raise ValueError("batch metadata exceeds 300000 characters")
    ids = [r["id"] for r in rows if isinstance(r, dict) and type(r.get("id")) in (str, int)]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate row IDs")
    try:
        payload = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("batch must contain JSON-compatible rows") from exc
    # Bound unknown fields and JSON overhead as well as the editor's text limits.
    if len(payload.encode("utf-8")) > 4_000_000:
        raise ValueError("batch envelope exceeds storage limit")
    return payload


class BatchJobs:
    RETENTION_SECONDS = 24 * 60 * 60
    MAX_ACTIVE = 20
    MAX_JOBS = 50

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._owner = str(uuid.uuid4())
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._closed = False
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL, rows_json TEXT NOT NULL,
                results_json TEXT NOT NULL DEFAULT '[]', total INTEGER NOT NULL,
                done INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,
                updated_at REAL NOT NULL, expires_at REAL NOT NULL,
                owner TEXT, owner_pid INTEGER, error TEXT
            )""")
            self._cleanup(db)
            # A second live instance must not steal work from the first. A
            # crashed process (or a closed instance in this process) is resumed.
            for job_id, owner, pid in db.execute("SELECT id, owner, owner_pid FROM jobs WHERE status='running'").fetchall():
                if not self._owner_alive(owner, pid):
                    db.execute("UPDATE jobs SET status='queued', owner=NULL, owner_pid=NULL WHERE id=? AND status='running'", (job_id,))
        with _OWNERS_LOCK:
            _LIVE_OWNERS.add(self._owner)
        self._worker = threading.Thread(target=self._run, name="neurotext-local-batches", daemon=True)
        self._worker.start()

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _owner_alive(owner: str | None, pid: int | None) -> bool:
        if pid == os.getpid():
            with _OWNERS_LOCK:
                return owner in _LIVE_OWNERS
        if pid is None:
            return False
        if os.name == "nt":
            # os.kill(pid, 0) is not a safe process probe on Windows.
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel.OpenProcess(0x1000, False, pid)
            if not handle:
                return ctypes.get_last_error() == 5  # Access denied: assume live.
            try:
                code = wintypes.DWORD()
                return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
            finally:
                kernel.CloseHandle(handle)
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

    def _cleanup(self, db: sqlite3.Connection) -> None:
        db.execute("DELETE FROM jobs WHERE expires_at <= ?", (time.time(),))

    def submit(self, rows: list[dict]) -> str:
        if self._closed:
            raise RuntimeError("batch queue is closed")
        payload = _serialize_rows(rows)
        fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        now = time.time()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._cleanup(db)
            previous = db.execute("SELECT id FROM jobs WHERE fingerprint=?", (fingerprint,)).fetchone()
            if previous:
                return previous["id"]
            total, active = db.execute("SELECT COUNT(*), COALESCE(SUM(status IN ('queued','running')),0) FROM jobs").fetchone()
            if active >= self.MAX_ACTIVE:
                raise ValueError("queue has 20 active jobs; wait or delete a queued job")
            if total >= self.MAX_JOBS:
                raise ValueError("queue has 50 retained jobs; delete an old job")
            job_id = str(uuid.uuid4())
            db.execute("INSERT INTO jobs (id,fingerprint,status,rows_json,total,created_at,updated_at,expires_at) VALUES (?,?,'queued',?,?,?,?,?)",
                       (job_id, fingerprint, payload, len(rows), now, now, now + self.RETENTION_SECONDS))
        self._wake.set()
        return job_id

    @staticmethod
    def _public(row: sqlite3.Row, include_results: bool) -> dict:
        value = {key: row[key] for key in ("id", "status", "total", "done", "created_at", "updated_at", "expires_at", "error")}
        value["job_id"] = value["id"]
        value.update(storage="local", retention_hours=24, model_calls=0)
        if include_results:
            value["results"] = json.loads(row["results_json"])
        return value

    def poll(self, job_id: str) -> dict | None:
        with self._connect() as db:
            self._cleanup(db)
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            return self._public(row, True) if row else None

    def list_jobs(self) -> list[dict]:
        with self._connect() as db:
            self._cleanup(db)
            return [self._public(row, False) for row in db.execute("SELECT * FROM jobs ORDER BY created_at DESC, id")]

    def delete(self, job_id: str) -> bool:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._cleanup(db)
            row = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                return False
            if row["status"] == "running":
                raise ValueError("cannot delete a running job")
            db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        return True

    def _claim(self) -> sqlite3.Row | None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._cleanup(db)
            row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created_at, id LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE jobs SET status='running',owner=?,owner_pid=?,updated_at=? WHERE id=? AND status='queued'",
                           (self._owner, os.getpid(), time.time(), row["id"]))
            return row

    def _process(self, job: sqlite3.Row) -> None:
        rows = json.loads(job["rows_json"])
        results = json.loads(job["results_json"])
        for row in rows[job["done"]:]:
            if self._stop.is_set():
                with self._connect() as db:
                    db.execute("UPDATE jobs SET status='queued',owner=NULL,owner_pid=NULL WHERE id=? AND owner=?", (job["id"], self._owner))
                return
            result = edit_batch([row])[0]
            results.append(result)
            with self._connect() as db:
                changed = db.execute("UPDATE jobs SET results_json=?,done=?,updated_at=? WHERE id=? AND owner=?",
                                     (json.dumps(results, ensure_ascii=False), len(results), time.time(), job["id"], self._owner)).rowcount
            if not changed:
                return  # Expired while processing; do not recreate private data.
        with self._connect() as db:
            db.execute("UPDATE jobs SET status='completed',owner=NULL,owner_pid=NULL,updated_at=? WHERE id=? AND owner=?", (time.time(), job["id"], self._owner))

    def _run(self) -> None:
        while not self._stop.is_set():
            job = self._claim()
            if job is None:
                self._wake.wait(1)
                self._wake.clear()
                continue
            try:
                self._process(job)
            except Exception:
                # Never persist raw exception messages: they can contain input.
                with self._connect() as db:
                    db.execute("UPDATE jobs SET status='failed',owner=NULL,owner_pid=NULL,error='local_processing_failed',updated_at=? WHERE id=? AND owner=?", (time.time(), job["id"], self._owner))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop.set()
        self._wake.set()
        self._worker.join()
        with _OWNERS_LOCK:
            _LIVE_OWNERS.discard(self._owner)

    def __enter__(self) -> "BatchJobs":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
