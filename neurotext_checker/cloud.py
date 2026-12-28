"""Authenticated REST and official MCP Streamable HTTP service.

Run: python -m neurotext_checker.cloud. Credentials are environment-only.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from contextlib import asynccontextmanager
import hmac
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .engine import analyze_text as inspect_text, get_rule_sets
from .landing_brief import parse_kind
from .quality import run_quality

MAX_TEXT = 100_000
MAX_SUGGEST_TEXT = 40_000
MAX_BODY = 700_000


def validate_text(text: object, source: object = "<text>", limit: int = MAX_TEXT) -> tuple[str, str]:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must be a non-empty string")
    if len(text) > limit:
        raise OverflowError(f"text exceeds {limit} characters")
    if not isinstance(source, str) or len(source) > 200:
        raise ValueError("source must be a string of at most 200 characters")
    return text, source


class Guard:
    """Pure ASGI guard: never trust client-forwarded hosts or Origin headers."""

    def __init__(self, app, token: str, hosts: set[str], origins: set[str], rate: int = 120):
        self.app, self.token, self.hosts, self.origins = app, token, hosts, origins
        self.rate = rate
        self.clients: OrderedDict[str, tuple[float, int]] = OrderedDict()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {key.decode("latin1").lower(): value.decode("latin1") for key, value in scope["headers"]}

        async def reject(status: int, message: str):
            await JSONResponse({"error": message}, status_code=status)(scope, receive, send)

        host = headers.get("host", "").lower()
        # Strip an ordinary port, keeping IPv6 brackets intact.
        try:
            hostname = urlsplit("//" + host).hostname
        except ValueError:
            return await reject(421, "host not allowed")
        if hostname not in self.hosts:
            return await reject(421, "host not allowed")
        if headers.get("origin") and headers["origin"] not in self.origins:
            return await reject(403, "origin not allowed")
        # The login shell contains no submitted text, findings, rules, or credentials.
        public_shell = {"/", "/static/app.js", "/static/styles.css"}
        public_batch_shell = {"/batch", "/batch/", "/batch/app.js", "/batch/style.css"}
        public = (scope["path"] in ("/health", "/api/health") or
                  scope["method"] in ("GET", "HEAD") and scope["path"] in public_shell or
                  scope["method"] == "GET" and scope["path"] in public_batch_shell)
        if not public:
            supplied = headers.get("authorization", "")
            if not hmac.compare_digest(supplied.encode(), ("Bearer " + self.token).encode()):
                return await reject(401, "bearer authentication required")
            client = str((scope.get("client") or ("unknown", 0))[0])
            now = time.monotonic()
            since, count = self.clients.pop(client, (now, 0))
            if now - since >= 60:
                since, count = now, 0
            self.clients[client] = (since, count + 1)
            if len(self.clients) > 4096:
                self.clients.popitem(last=False)
            if count >= self.rate:
                return await reject(429, "request rate exceeded")
        if scope["method"] in ("POST", "PUT", "PATCH"):
            chunks, total = [], 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                total += len(chunk)
                if total > MAX_BODY:
                    return await reject(413, "request body too large")
                chunks.append(chunk)
                if not message.get("more_body", False):
                    break
            replayed = False

            async def replay():
                nonlocal replayed
                if not replayed:
                    replayed = True
                    return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
                return await receive()
            guarded_receive = replay
        else:
            guarded_receive = receive

        async def secure_send(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + [
                    (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                ]
            await send(message)
        await self.app(scope, guarded_receive, secure_send)


def create_app(token: str | None = None, *, advisor=None, rate: int = 120, batch_db_path=None):
    token = token if token is not None else os.environ.get("NEUROTEXT_API_TOKEN", "")
    if len(token) < 24:
        raise RuntimeError("NEUROTEXT_API_TOKEN of at least 24 characters is required")
    hosts = {"localhost", "127.0.0.1", "testserver"}
    hosts.update(x.strip().lower() for x in os.environ.get("NEUROTEXT_ALLOWED_HOSTS", "").split(",") if x.strip())
    for variable in ("RAILWAY_PUBLIC_DOMAIN", "RAILWAY_PRIVATE_DOMAIN"):
        if os.environ.get(variable):
            hosts.add(os.environ[variable].lower())
    origins = {x.strip() for x in os.environ.get("NEUROTEXT_ALLOWED_ORIGINS", "").split(",") if x.strip()}
    origins.update(f"https://{host}" for host in hosts if host not in {"testserver", "localhost", "127.0.0.1"})
    origins.update({"http://localhost:8766", "http://127.0.0.1:8766"})
    mcp = FastMCP("Neurotext Checker", stateless_http=True, json_response=True,
                  streamable_http_path="/mcp", transport_security=TransportSecuritySettings(
                      enable_dns_rebinding_protection=False))  # exact guard applies to all routes
    slots = asyncio.Semaphore(4)
    from .batch_cloud import BatchCloud
    batches = BatchCloud(batch_db_path)

    def advisor_module():
        if advisor is not None:
            return advisor
        from . import advisor as implementation
        return implementation

    @mcp.tool()
    async def analyze_text(text: str | None = None, source: str = "<text>", kind: str = "article", document: dict | None = None, language: str = "auto") -> dict:
        """Check Russian or English text style. Use language=auto, ru or en. For client reports, presentations, slides and partner-facing UI use check_client_presentation, or explicitly kind=presentation (landing also enables these checks): empty evidence placeholders, internal validation/tasks, ambiguous set references, empty evidence sections and third-person references to the recipient. Default article does not enable client-presentation rules. kind=publication checks editorial article structure. Submit text OR document with labelled blocks (id, role, text, optional context_id), context.surface article|ui. UI controls support contextual AISPLAINING. No model call or automatic editing."""
        if document is None:
            text, source = validate_text(text, source)
        else:
            if text is not None:
                raise ValueError("submit text or document, not both")
            from .structured import normalize_document
            rendered, _ = normalize_document(document)
            _, source = validate_text(rendered, source)
        kind = parse_kind(kind)
        async with slots:
            report = await asyncio.to_thread(inspect_text, text, source, kind=kind, document=document, language=language)
        return report.as_dict()

    @mcp.tool()
    async def check_client_presentation(text: str | None = None, source: str = "<text>", document: dict | None = None, language: str = "auto") -> dict:
        """Check client/partner reports, presentations, slides and business UI for needless absence messages, internal research/review statuses, instructions to the author, ambiguous inherited sets, empty evidence sections and third-person references to the recipient. Always enables all presentation.* checks; no kind argument is needed. Submit text OR labelled document blocks. Returns exact spans, block offsets and editing suggestions. Preserves factual limits, meaningful uncertainty, operational errors, quotations and UI controls. No model calls or text deletion. To remove whitelisted empty placeholders use submit_text_batch with row type=presentation; locks and factual tokens remain protected."""
        return await analyze_text(text=text, source=source, kind="presentation", document=document, language=language)

    async def quality_operation(operation: str, payload: dict) -> dict:
        async with slots:
            return await asyncio.to_thread(run_quality, operation, payload)

    @mcp.tool()
    async def check_audience_quality(text: str, audience: str = "newcomer", kind: str = "article",
                                     goal: str = "", expected_takeaways: list[str] | None = None,
                                     glossary: dict[str, str] | None = None, language: str = "auto") -> dict:
        """Check a draft against a specified audience and editorial brief. Returns candidate evidence for reader questions, expected takeaways and unexplained terms; human understanding is never certified. No model calls."""
        return await quality_operation("audience", {"text": text, "audience": audience, "kind": kind,
                     "goal": goal, "expected_takeaways": expected_takeaways, "glossary": glossary, "language": language})

    @mcp.tool()
    async def check_delivery_quality(audience: str, goal: str, expected_takeaways: list[str],
                               text: str | None = None, document: dict | None = None,
                               kind: str = "publication", glossary: dict[str, str] | None = None,
                               language: str = "auto") -> dict:
        """Check style and reader evidence together; audience, goal and key takeaways are required. No model calls."""
        return await quality_operation("delivery", {"text": text, "document": document, "audience": audience,
                       "goal": goal, "expected_takeaways": expected_takeaways, "kind": kind,
                       "glossary": glossary, "language": language})


    @mcp.tool()
    async def compare_text_revisions(original: str, revised: str, protected_phrases: list[str] | None = None,
                                     required_claims: list[str] | None = None) -> dict:
        """Compare a source and edited text, with evidence of changed facts, protected phrases and claim candidates. Does not certify factual accuracy or semantic equivalence. No model calls."""
        return await quality_operation("compare", {"original": original, "revised": revised,
                     "protected_phrases": protected_phrases, "required_claims": required_claims})

    @mcp.tool()
    async def analyze_text_corpus(documents: list[dict]) -> dict:
        """Analyze up to 100 documents with stable id, text, optional kind/source/model. Frequency of editorial rules, affected documents and repeated templates, with evidence. Stateless, no automatic learning or model calls."""
        return await quality_operation("corpus", {"documents": documents})

    @mcp.tool()
    async def get_rules(language: str = "ru") -> dict:
        """List editable builtin/custom regexes and conditional_rules from the shared engine, including all presentation.* checks and their kinds. For client materials call check_client_presentation; it selects the correct mode automatically. No rule mutation is exposed."""
        return {**get_rule_sets(language=language), "mutable": False, "client_presentation": {"tool": "check_client_presentation", "kind": "presentation", "edit_tool": "submit_text_batch", "row_type": "presentation"}}

    @mcp.tool()
    async def suggest_edits(text: str, allow_external: bool = False) -> dict:
        """Suggest edits. External OpenRouter processing requires explicit allow_external=true; weekly budget applies."""
        text, _ = validate_text(text, limit=MAX_SUGGEST_TEXT)
        if not isinstance(allow_external, bool):
            raise ValueError("allow_external must be a boolean")
        async with slots:
            try:
                return await asyncio.to_thread(advisor_module().suggest_edits, text, allow_external=allow_external)
            except Exception:
                raise ValueError("advisor unavailable") from None

    @mcp.tool()
    async def budget_status() -> dict:
        """Return weekly spending and remaining advisor budget, without credentials."""
        try:
            return await asyncio.to_thread(advisor_module().budget_status)
        except Exception:
            raise ValueError("budget unavailable") from None

    @mcp.tool()
    async def submit_text_batch(rows: list[dict]) -> dict:
        """Queue up to 100 rows (id, text, keywords, locked, type) for guarded editing. Use type=presentation for client reports/slides: remove only whitelisted empty evidence placeholders, preserve locks/factual tokens, and recheck all client-copy rules. Other types: card, seo, post. Text/results stay on this server for 24 hours. No LLM calls or fact verification."""
        try:
            return await batches.submit(rows)
        except ValueError:
            raise ValueError("invalid batch request") from None
        except Exception:
            raise ValueError("batch service unavailable") from None

    @mcp.tool()
    async def get_text_batch(job_id: str) -> dict:
        """Return a submitted batch's progress/results from the shared 24-hour server history."""
        try:
            result = await batches.poll(job_id)
            return result or {"error": "job not found"}
        except ValueError:
            raise ValueError("invalid job ID") from None
        except Exception:
            raise ValueError("batch service unavailable") from None

    async def health(request):
        return JSONResponse({"ok": True})

    async def rest(request):
        try:
            if request.url.path == "/api/rules":
                return JSONResponse(await get_rules(request.query_params.get("language", "ru")))
            if request.url.path == "/api/budget":
                return JSONResponse(await budget_status())
            if "application/json" not in request.headers.get("content-type", "").lower():
                return JSONResponse({"error": "application/json required"}, status_code=415)
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("JSON object required")
            if request.url.path == "/api/analyze":
                result = await analyze_text(
                    text=payload.get("text"), source=payload.get("source", "<text>"),
                    document=payload.get("document"),
                    kind=parse_kind(payload.get("kind", "article")), language=payload.get("language", "auto"),
                )
            elif request.url.path.startswith("/api/quality/"):
                result = await quality_operation(request.path_params["operation"], payload)
            else:
                text, _ = validate_text(payload.get("text"), limit=MAX_SUGGEST_TEXT)
                result = await suggest_edits(text, payload.get("allow_external", False))
            return JSONResponse(result)
        except OverflowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)
        except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except Exception:
            # Provider errors must not disclose credentials, request text or internal traces.
            return JSONResponse({"error": "service unavailable"}, status_code=503)

    @asynccontextmanager
    async def lifespan(app):
        async with mcp.session_manager.run():
            try:
                yield
            finally:
                await asyncio.to_thread(batches.close)

    web = Path(__file__).parent / "web"
    async def homepage(request):
        return FileResponse(web / "index.html")

    async def batch_redirect(request):
        return RedirectResponse("/batch/", status_code=307)

    routes = [Route("/health", health), Route("/api/health", health),
              Route("/", homepage),
              Route("/api/analyze", rest, methods=["POST"]), Route("/api/rules", rest),
              Route("/api/suggest", rest, methods=["POST"]), Route("/api/budget", rest),
              Route("/api/quality/{operation:str}", rest, methods=["POST"]),
              Route("/batch", batch_redirect), Mount("/batch", batches.app),
              Mount("/static", StaticFiles(directory=web)), Mount("/", mcp.streamable_http_app())]
    app = Starlette(routes=routes, lifespan=lifespan)
    app.state.mcp = mcp
    app.state.batch = batches
    return Guard(app, token, hosts, origins, rate)


def main():
    import uvicorn
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8767")),
                proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
