"""Vector stores. SQLite (default, zero setup) and Postgres + pgvector (production)."""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from .chunking import RawChunk


@dataclass
class Chunk:
    id: str
    doc_id: str
    doc_name: str
    ord: int
    heading: str
    text: str
    tokens: int
    scores: dict[str, float] = field(default_factory=dict)


@dataclass
class Document:
    id: str
    name: str
    sha: str
    chunks: int
    tokens: int
    created: float


class Store(Protocol):
    def add_document(self, name: str, content: str, chunks: list[RawChunk], vectors: np.ndarray) -> tuple[Document, bool]: ...
    def get_content(self, doc_id: str) -> tuple[str, str] | None: ...
    def delete_document(self, doc_id: str) -> bool: ...
    def list_documents(self) -> list[Document]: ...
    def all_chunks(self) -> list[Chunk]: ...
    def search_dense(self, vec: np.ndarray, k: int) -> list[tuple[str, float]]: ...
    def version(self) -> int: ...
    def ping(self) -> bool: ...


def content_sha(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()[:16]


class SQLiteStore:
    """Brute-force cosine search over a cached float32 matrix. Fine up to ~100k chunks."""

    def __init__(self, path: Path, dim: int):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.dim = dim
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents(
              id TEXT PRIMARY KEY, name TEXT NOT NULL, sha TEXT NOT NULL UNIQUE, content TEXT NOT NULL,
              n_chunks INTEGER NOT NULL, n_tokens INTEGER NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS chunks(
              id TEXT PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              ord INTEGER NOT NULL, heading TEXT NOT NULL, text TEXT NOT NULL, tokens INTEGER NOT NULL,
              emb BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id);
            """
        )
        self._db.execute("PRAGMA foreign_keys=ON")
        self._ver = 0
        self._cache: tuple[int, list[str], np.ndarray] | None = None

    def add_document(self, name, content, chunks, vectors):
        sha = content_sha(content)
        with self._lock:
            row = self._db.execute("SELECT id,name,sha,n_chunks,n_tokens,created FROM documents WHERE sha=?", (sha,)).fetchone()
            if row:  # idempotent: the same content is never ingested twice
                return Document(*row), False
            doc = Document(uuid.uuid4().hex[:12], name, sha, len(chunks), sum(c.tokens for c in chunks), time.time())
            with self._db:
                self._db.execute(
                    "INSERT INTO documents VALUES(?,?,?,?,?,?,?)",
                    (doc.id, doc.name, doc.sha, content, doc.chunks, doc.tokens, doc.created),
                )
                self._db.executemany(
                    "INSERT INTO chunks VALUES(?,?,?,?,?,?,?)",
                    [(f"{doc.id}:{c.ord}", doc.id, c.ord, c.heading, c.text, c.tokens, vectors[i].astype(np.float32).tobytes())
                     for i, c in enumerate(chunks)],
                )
            self._ver += 1
            return doc, True

    def get_content(self, doc_id):
        with self._lock:
            r = self._db.execute("SELECT name, content FROM documents WHERE id=?", (doc_id,)).fetchone()
        return (r[0], r[1]) if r else None

    def delete_document(self, doc_id):
        with self._lock, self._db:
            n = self._db.execute("DELETE FROM documents WHERE id=?", (doc_id,)).rowcount
            self._db.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        if n:
            self._ver += 1
        return bool(n)

    def list_documents(self):
        with self._lock:
            rows = self._db.execute("SELECT id,name,sha,n_chunks,n_tokens,created FROM documents ORDER BY created DESC").fetchall()
        return [Document(*r) for r in rows]

    def all_chunks(self):
        with self._lock:
            rows = self._db.execute(
                "SELECT c.id,c.doc_id,d.name,c.ord,c.heading,c.text,c.tokens FROM chunks c JOIN documents d ON d.id=c.doc_id "
                "ORDER BY d.created, c.ord"
            ).fetchall()
        return [Chunk(*r) for r in rows]

    def _matrix(self):
        with self._lock:
            if self._cache and self._cache[0] == self._ver:
                return self._cache[1], self._cache[2]
            rows = self._db.execute("SELECT id, emb FROM chunks").fetchall()
            ids = [r[0] for r in rows]
            mat = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32).reshape(len(rows), self.dim) if rows else np.zeros((0, self.dim), np.float32)
            self._cache = (self._ver, ids, mat)
            return ids, mat

    def search_dense(self, vec, k):
        ids, mat = self._matrix()
        if not ids:
            return []
        sims = mat @ vec.astype(np.float32)
        top = np.argsort(-sims)[:k]
        return [(ids[i], float(sims[i])) for i in top]

    def version(self):
        return self._ver

    def ping(self):
        with self._lock:
            self._db.execute("SELECT 1")
        return True


class PgVectorStore:
    """Postgres + pgvector (cosine distance, HNSW index). Enabled by setting DATABASE_URL."""

    def __init__(self, url: str, dim: int):
        import psycopg
        from pgvector.psycopg import register_vector

        self.dim = dim
        self._url = url
        self._psycopg = psycopg
        self._register = register_vector
        with self._conn(register=False) as c:
            c.execute("CREATE EXTENSION IF NOT EXISTS vector")
        with self._conn() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS documents(
                     id text PRIMARY KEY, name text NOT NULL, sha text NOT NULL UNIQUE, content text NOT NULL,
                     n_chunks int NOT NULL, n_tokens int NOT NULL, created double precision NOT NULL)"""
            )
            c.execute(
                f"""CREATE TABLE IF NOT EXISTS chunks(
                     id text PRIMARY KEY, doc_id text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                     ord int NOT NULL, heading text NOT NULL, text text NOT NULL, tokens int NOT NULL,
                     emb vector({dim}) NOT NULL)"""
            )
            c.execute("CREATE INDEX IF NOT EXISTS chunks_emb ON chunks USING hnsw (emb vector_cosine_ops)")
        self._ver = 0

    def _conn(self, register: bool = True):
        c = self._psycopg.connect(self._url, autocommit=True)
        if register:
            self._register(c)
        return c

    def add_document(self, name, content, chunks, vectors):
        sha = content_sha(content)
        with self._conn() as c:
            row = c.execute("SELECT id,name,sha,n_chunks,n_tokens,created FROM documents WHERE sha=%s", (sha,)).fetchone()
            if row:
                return Document(*row), False
            doc = Document(uuid.uuid4().hex[:12], name, sha, len(chunks), sum(x.tokens for x in chunks), time.time())
            with c.transaction():
                c.execute("INSERT INTO documents VALUES(%s,%s,%s,%s,%s,%s,%s)",
                          (doc.id, doc.name, doc.sha, content, doc.chunks, doc.tokens, doc.created))
                for i, ch in enumerate(chunks):
                    c.execute("INSERT INTO chunks VALUES(%s,%s,%s,%s,%s,%s,%s)",
                              (f"{doc.id}:{ch.ord}", doc.id, ch.ord, ch.heading, ch.text, ch.tokens, vectors[i]))
        self._ver += 1
        return doc, True

    def get_content(self, doc_id):
        with self._conn() as c:
            r = c.execute("SELECT name, content FROM documents WHERE id=%s", (doc_id,)).fetchone()
        return (r[0], r[1]) if r else None

    def delete_document(self, doc_id):
        with self._conn() as c:
            n = c.execute("DELETE FROM documents WHERE id=%s", (doc_id,)).rowcount
        if n:
            self._ver += 1
        return bool(n)

    def list_documents(self):
        with self._conn() as c:
            rows = c.execute("SELECT id,name,sha,n_chunks,n_tokens,created FROM documents ORDER BY created DESC").fetchall()
        return [Document(*r) for r in rows]

    def all_chunks(self):
        with self._conn() as c:
            rows = c.execute(
                "SELECT c.id,c.doc_id,d.name,c.ord,c.heading,c.text,c.tokens FROM chunks c JOIN documents d ON d.id=c.doc_id "
                "ORDER BY d.created, c.ord"
            ).fetchall()
        return [Chunk(*r) for r in rows]

    def search_dense(self, vec, k):
        with self._conn() as c:
            rows = c.execute("SELECT id, 1 - (emb <=> %s) FROM chunks ORDER BY emb <=> %s LIMIT %s", (vec, vec, k)).fetchall()
        return [(r[0], float(r[1])) for r in rows]

    def version(self):
        return self._ver

    def ping(self):
        with self._conn() as c:
            c.execute("SELECT 1")
        return True


def make_store(database_url: str | None, data_dir: Path, dim: int) -> Store:
    if database_url:
        return PgVectorStore(database_url, dim)
    return SQLiteStore(data_dir / "lumen.db", dim)
