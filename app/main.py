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
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import hash_password, load_secret, make_token, read_token, valid_email, verify_password
from .config import Settings, load_settings
from .feedback import FeedbackLog
from .pipeline import Engine, IngestError, extract_text
from .store import PUBLIC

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


class Feedback(BaseModel):
    rating: str = Field(pattern="^(up|down)$")
    question: str = Field(max_length=1000)
    answer: str = Field(max_length=4000)
    comment: str = Field(default="", max_length=1000)
    grounded: bool = True
    confidence: float = 0.0
    model: str = ""


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=200)


PUBLIC_API = {"/api/config", "/api/auth/signup", "/api/auth/login"}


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
    feedback_log = FeedbackLog(s.data_dir / "feedback.db")
    secret = load_secret(s.data_dir) if s.auth_mode == "accounts" else b""
    app = FastAPI(title="Lumen RAG", version="1.0.0", description="Production-style retrieval-augmented generation API")
    app.state.engine = engine

    @app.middleware("http")
    async def guard(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        path = request.url.path
        request.state.owner = PUBLIC
        if path.startswith("/api/"):
            bearer = request.headers.get("authorization", "")
            if s.api_key and not secrets.compare_digest(bearer, f"Bearer {s.api_key}"):
                return JSONResponse({"detail": "Missing or invalid API key."}, 401, headers={"x-request-id": rid})
            if s.auth_mode == "accounts" and path not in PUBLIC_API:
                email = read_token(bearer.removeprefix("Bearer "), secret) if bearer.startswith("Bearer ") else None
                if not email:
                    return JSONResponse({"detail": "Please sign in."}, 401, headers={"x-request-id": rid})
                request.state.owner = email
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

    def owner_of(request: Request) -> str:
        return request.state.owner

    # ---- accounts ----------------------------------------------------------------------------
    @app.get("/api/config")
    def public_config():
        return {"auth": "accounts" if s.auth_mode == "accounts" else ("key" if s.api_key else "none")}

    def require_accounts():
        if s.auth_mode != "accounts":
            raise HTTPException(404, "Accounts are not enabled on this server.")

    @app.post("/api/auth/signup", status_code=201)
    def signup(body: Credentials, e: Engine = Depends(dep)):
        require_accounts()
        email = body.email.strip().lower()
        if not valid_email(email):
            raise HTTPException(422, "Enter a valid email address.")
        if not e.store.create_user(email, hash_password(body.password)):
            raise HTTPException(409, "An account with this email already exists. Try signing in.")
        return {"token": make_token(email, secret), "email": email}

    @app.post("/api/auth/login")
    def login(body: Credentials, e: Engine = Depends(dep)):
        require_accounts()
        email = body.email.strip().lower()
        stored = e.store.get_user(email)
        # same message for unknown email and wrong password, and the hash is always computed, to avoid user enumeration
        if not verify_password(body.password, stored or hash_password("x" * 8, 1000)) or not stored:
            raise HTTPException(401, "Incorrect email or password.")
        return {"token": make_token(email, secret), "email": email}

    @app.get("/api/auth/me")
    def me(request: Request):
        return {"email": request.state.owner if s.auth_mode == "accounts" else None}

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
    def list_documents(request: Request, e: Engine = Depends(dep)):
        return {"documents": [doc_json(d) for d in e.store.list_documents(owner_of(request))]}

    @app.post("/api/documents", status_code=201)
    async def upload(request: Request, file: UploadFile = File(...), e: Engine = Depends(dep)):
        data = await file.read(s.max_upload_mb * 1024 * 1024 + 1)
        if len(data) > s.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"File is larger than {s.max_upload_mb} MB.")
        try:
            doc, created = e.ingest(file.filename or "untitled", extract_text(file.filename or "", data), owner_of(request))
        except IngestError as err:
            raise HTTPException(422, str(err))
        return {**doc_json(doc), "created_new": created}

    @app.post("/api/documents/text", status_code=201)
    def add_text(body: TextDoc, request: Request, e: Engine = Depends(dep)):
        try:
            doc, created = e.ingest(body.name, body.text, owner_of(request))
        except IngestError as err:
            raise HTTPException(422, str(err))
        return {**doc_json(doc), "created_new": created}

    @app.get("/api/documents/{doc_id}")
    def get_document(doc_id: str, request: Request, e: Engine = Depends(dep)):
        got = e.store.get_content(doc_id, owner_of(request))
        if not got:
            raise HTTPException(404, "Document not found.")
        return {"id": doc_id, "name": got[0], "text": got[1]}

    @app.delete("/api/documents/{doc_id}", status_code=204)
    def delete_document(doc_id: str, request: Request, e: Engine = Depends(dep)):
        if not e.store.delete_document(doc_id, owner_of(request)):
            raise HTTPException(404, "Document not found.")

    @app.post("/api/samples", status_code=201)
    def load_samples(request: Request, e: Engine = Depends(dep)):
        added = []
        for p in sorted((ROOT / "samples").glob("*.md")):
            doc, created = e.ingest(p.name, p.read_text(), owner_of(request))
            if created:
                added.append(doc_json(doc))
        return {"added": added}

    # ---- chat --------------------------------------------------------------------------------
    @app.post("/api/chat")
    def chat(body: ChatRequest, request: Request, e: Engine = Depends(dep)):
        return e.answer(body.question, [t.model_dump() for t in body.history], owner_of(request))

    @app.post("/api/chat/stream")
    def chat_stream(body: ChatRequest, request: Request, e: Engine = Depends(dep)):
        history = [t.model_dump() for t in body.history]
        owner = owner_of(request)

        def gen():
            for event, data in e.answer_events(body.question, history, owner):
                yield f"event: {event}\ndata: {json.dumps(data)}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"cache-control": "no-cache", "x-accel-buffering": "no"})

    @app.post("/api/feedback", status_code=201)
    def give_feedback(body: Feedback, request: Request, e: Engine = Depends(dep)):
        feedback_log.add(owner_of(request), body.rating, body.question, body.answer, body.comment, body.grounded, body.confidence, body.model)
        e.metrics.record_feedback(body.rating)
        return {"ok": True}

    @app.get("/api/feedback/summary")
    def feedback_summary(request: Request):
        return feedback_log.summary(owner_of(request))

    @app.get("/metrics", include_in_schema=False)
    def prometheus(request: Request, e: Engine = Depends(dep)):
        if s.api_key and not secrets.compare_digest(request.headers.get("authorization", ""), f"Bearer {s.api_key}"):
            raise HTTPException(401, "Missing or invalid API key.")
        return PlainTextResponse(e.metrics.prometheus(), media_type="text/plain; version=0.0.4")

    @app.get("/api/status")
    def status(request: Request, e: Engine = Depends(dep)):
        docs = e.store.list_documents(owner_of(request))
        return {
            "generator": e.generator.name, "embedder": e.embedder.name,
            "store": type(e.store).__name__, "documents": len(docs),
            "chunks": sum(d.chunks for d in docs), "metrics": e.metrics.snapshot(),
            "auth_required": bool(s.api_key),
        }

    app.mount("/assets", StaticFiles(directory=ROOT / "static"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(ROOT / "static" / "index.html")

    return app

