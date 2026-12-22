"""Runtime configuration, read once from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    database_url: str | None      # postgresql://... enables the pgvector store
    api_key: str | None           # if set, /api/* requires "Authorization: Bearer <key>"
    auth_mode: str                # none | accounts (sign-up / sign-in, one private library per user)
    llm_provider: str             # extractive | anthropic | openai
    llm_model: str
    embeddings: str               # hashing | openai
    embed_model: str
    embed_dim: int
    reranker: str                 # feature | cross-encoder | none
    chunk_tokens: int
    chunk_overlap: int
    top_k: int
    context_budget: int           # max tokens of retrieved context sent to the model
    history_budget: int           # max tokens of chat history sent to the model
    max_upload_mb: int
    rate_limit_per_min: int
    price_in_per_mtok: float      # optional, for cost estimates in /metrics
    price_out_per_mtok: float
    min_confidence: float         # below this the app abstains instead of answering


def load_settings() -> Settings:
    provider = os.getenv("LLM_PROVIDER", "").lower()
    if not provider:
        if os.getenv("ANTHROPIC_API_KEY"):
            provider = "anthropic"
        elif os.getenv("OPENAI_API_KEY"):
            provider = "openai"
        else:
            provider = "extractive"
    default_model = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o-mini"}.get(provider, "extractive")
    emb = os.getenv("EMBEDDINGS", "hashing").lower()
    return Settings(
        data_dir=Path(os.getenv("DATA_DIR", "data")),
        database_url=os.getenv("DATABASE_URL") or None,
        api_key=os.getenv("API_KEY") or None,
        auth_mode=os.getenv("AUTH_MODE", "none").lower(),
        llm_provider=provider,
        llm_model=os.getenv("LLM_MODEL", default_model),
        embeddings=emb,
        embed_model=os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5" if emb == "local" else "text-embedding-3-small"),
        embed_dim=_int("EMBED_DIM", 1536 if emb == "openai" else 1024),
        reranker=os.getenv("RERANKER", "feature").lower(),
        chunk_tokens=_int("CHUNK_TOKENS", 180),
        chunk_overlap=_int("CHUNK_OVERLAP", 30),
        top_k=_int("TOP_K", 5),
        context_budget=_int("CONTEXT_BUDGET", 1400),
        history_budget=_int("HISTORY_BUDGET", 400),
        max_upload_mb=_int("MAX_UPLOAD_MB", 5),
        rate_limit_per_min=_int("RATE_LIMIT_PER_MIN", 60),
        price_in_per_mtok=_float("PRICE_IN_PER_MTOK", 0.0),
        price_out_per_mtok=_float("PRICE_OUT_PER_MTOK", 0.0),
        min_confidence=_float("MIN_CONFIDENCE", 0.35),
    )
