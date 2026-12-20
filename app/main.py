"""FastAPI application: REST + Server-Sent Events API and the static web UI."""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import Settings, load_settings
from .pipeline import Engine, IngestError, extract_text

ROOT = Path(__file__).resolve().parent.parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    history: list[Turn] = Field(default_factory=list, max_length=20)


class TextDoc(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=10, max_length=2_000_000)


class RateLimiter:
    """Per-client token bucket kept in memory (use a shared store such as Redis behind several workers)."""

    def __init__(self, per_minute: int):
        self.rate, self.cap = per_minute / 60.0, float(per_minute)
        self.state: dict[str, tuple[float, float]] = {}
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            tokens, last = self.state.get(key, (self.cap, now))
            tokens = min(self.cap, tokens + (now - last) * self.rate)
            if tokens < 1:
                self.state[key] = (tokens, now)
                return False
            self.state[key] = (tokens - 1, now)
            return True


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or load_settings()
    engine = Engine(s)
    limiter = RateLimiter(s.rate_limit_per_min)
    app = FastAPI(title="Lumen RAG", version="1.0.0", description="Production-style retrieval-augmented generation API")
    app.state.engine = engine

    @app.middleware("http")
    async def guard(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        path = request.url.path
        if path.startswith("/api/"):
            if s.api_key and not secrets.compare_digest(request.headers.get("authorization", ""), f"Bearer {s.api_key}"):
                return JSONResponse({"detail": "Missing or invalid API key."}, 401, headers={"x-request-id": rid})
            client = request.client.host if request.client else "unknown"
            if not limiter.allow(client):
                return JSONResponse({"detail": "Too many requests. Please wait a moment."}, 429, headers={"retry-after": "5", "x-request-id": rid})
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        response.headers["server-timing"] = f"app;dur={(time.perf_counter() - started) * 1000:.0f}"
        response.headers.setdefault("x-content-type-options", "nosniff")
        response.headers.setdefault("referrer-policy", "no-referrer")
        return response

    def dep() -> Engine:
        return engine

    # ---- health ------------------------------------------------------------------------------
    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz(e: Engine = Depends(dep)):
        try:
            e.store.ping()
        except Exception:
            raise HTTPException(503, "Store unavailable")
        return {"status": "ready"}

    # ---- documents ---------------------------------------------------------------------------
    def doc_json(d):
        return {"id": d.id, "name": d.name, "chunks": d.chunks, "tokens": d.tokens, "created": d.created}

    @app.get("/api/documents")
    def list_documents(e: Engine = Depends(dep)):
        return {"documents": [doc_json(d) for d in e.store.list_documents()]}

    @app.post("/api/documents", status_code=201)
    async def upload(file: UploadFile = File(...), e: Engine = Depends(dep)):
        data = await file.read(s.max_upload_mb * 1024 * 1024 + 1)
        if len(data) > s.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"File is larger than {s.max_upload_mb} MB.")
        try:
            doc, created = e.ingest(file.filename or "untitled", extract_text(file.filename or "", data))
        except IngestError as err:
            raise HTTPException(422, str(err))
        return {**doc_json(doc), "created_new": created}

    @app.post("/api/documents/text", status_code=201)
    def add_text(body: TextDoc, e: Engine = Depends(dep)):
        try:
            doc, created = e.ingest(body.name, body.text)
        except IngestError as err:
            raise HTTPException(422, str(err))
        return {**doc_json(doc), "created_new": created}

    @app.get("/api/documents/{doc_id}")
    def get_document(doc_id: str, e: Engine = Depends(dep)):
        got = e.store.get_content(doc_id)
        if not got:
            raise HTTPException(404, "Document not found.")
        return {"id": doc_id, "name": got[0], "text": got[1]}

    @app.delete("/api/documents/{doc_id}", status_code=204)
    def delete_document(doc_id: str, e: Engine = Depends(dep)):
        if not e.store.delete_document(doc_id):
            raise HTTPException(404, "Document not found.")

    @app.post("/api/samples", status_code=201)
    def load_samples(e: Engine = Depends(dep)):
        added = []
        for p in sorted((ROOT / "samples").glob("*.md")):
            doc, created = e.ingest(p.name, p.read_text())
            if created:
                added.append(doc_json(doc))
        return {"added": added}

    # ---- chat --------------------------------------------------------------------------------
    @app.post("/api/chat")
    def chat(body: ChatRequest, e: Engine = Depends(dep)):
        return e.answer(body.question, [t.model_dump() for t in body.history])

    @app.post("/api/chat/stream")
    def chat_stream(body: ChatRequest, e: Engine = Depends(dep)):
        history = [t.model_dump() for t in body.history]

        def gen():
            for event, data in e.answer_events(body.question, history):
                yield f"event: {event}\ndata: {json.dumps(data)}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"cache-control": "no-cache", "x-accel-buffering": "no"})

    @app.get("/api/status")
    def status(e: Engine = Depends(dep)):
        docs = e.store.list_documents()
        return {
            "generator": e.generator.name, "embedder": e.embedder.name,
            "store": type(e.store).__name__, "documents": len(docs),
            "chunks": sum(d.chunks for d in docs), "metrics": e.metrics,
            "auth_required": bool(s.api_key),
        }

    app.mount("/assets", StaticFiles(directory=ROOT / "static"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(ROOT / "static" / "index.html")

    return app

