"""Vector stores. SQLite (default, zero setup) and Postgres + pgvector (production).

Every document belongs to an owner ("public" when accounts are off, the user's email when they are on), and every
read, search and delete is scoped to that owner, so one user can never retrieve another user's passages."""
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

PUBLIC = "public"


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
    def add_document(self, name: str, content: str, chunks: list[RawChunk], vectors: np.ndarray, owner: str = PUBLIC) -> tuple[Document, bool]: ...
    def get_content(self, doc_id: str, owner: str = PUBLIC) -> tuple[str, str] | None: ...
    def delete_document(self, doc_id: str, owner: str = PUBLIC) -> bool: ...
    def list_documents(self, owner: str = PUBLIC) -> list[Document]: ...
    def all_chunks(self, owner: str = PUBLIC) -> list[Chunk]: ...
    def search_dense(self, vec: np.ndarray, k: int, owner: str = PUBLIC) -> list[tuple[str, float]]: ...
    def create_user(self, email: str, pw_hash: str) -> bool: ...
    def get_user(self, email: str) -> str | None: ...
    def version(self) -> int: ...
    def ping(self) -> bool: ...


def content_sha(content: str, owner: str = PUBLIC) -> str:
    """Per-owner content hash: the same file may live in several libraries, but never twice in one."""
    data = content if owner == PUBLIC else f"{owner}\0{content}"
    return hashlib.sha256(data.encode()).hexdigest()[:16]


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
            CREATE TABLE IF NOT EXISTS users(email TEXT PRIMARY KEY, pw_hash TEXT NOT NULL, created REAL NOT NULL);
            """
        )
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(documents)")}
        if "owner" not in cols:  # migrate databases created before accounts existed
            self._db.execute("ALTER TABLE documents ADD COLUMN owner TEXT NOT NULL DEFAULT 'public'")
        self._db.execute("CREATE INDEX IF NOT EXISTS documents_owner ON documents(owner)")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._ver = 0
        self._cache: tuple[int, list[str], np.ndarray, np.ndarray] | None = None

    # ---- documents ------------------------------------------------------------------------
    def add_document(self, name, content, chunks, vectors, owner=PUBLIC):
        sha = content_sha(content, owner)
        with self._lock:
            row = self._db.execute("SELECT id,name,sha,n_chunks,n_tokens,created FROM documents WHERE sha=?", (sha,)).fetchone()
            if row:  # idempotent: the same content is never ingested twice into one library
                return Document(*row), False
            doc = Document(uuid.uuid4().hex[:12], name, sha, len(chunks), sum(c.tokens for c in chunks), time.time())
            with self._db:
                self._db.execute(
                    "INSERT INTO documents(id,name,sha,content,n_chunks,n_tokens,created,owner) VALUES(?,?,?,?,?,?,?,?)",
                    (doc.id, doc.name, doc.sha, content, doc.chunks, doc.tokens, doc.created, owner),
                )
                self._db.executemany(
                    "INSERT INTO chunks VALUES(?,?,?,?,?,?,?)",
                    [(f"{doc.id}:{c.ord}", doc.id, c.ord, c.heading, c.text, c.tokens, vectors[i].astype(np.float32).tobytes())
                     for i, c in enumerate(chunks)],
                )
            self._ver += 1
            return doc, True

    def get_content(self, doc_id, owner=PUBLIC):
        with self._lock:
            r = self._db.execute("SELECT name, content FROM documents WHERE id=? AND owner=?", (doc_id, owner)).fetchone()
        return (r[0], r[1]) if r else None

    def delete_document(self, doc_id, owner=PUBLIC):
        with self._lock, self._db:
            n = self._db.execute("DELETE FROM documents WHERE id=? AND owner=?", (doc_id, owner)).rowcount
            if n:
                self._db.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        if n:
            self._ver += 1
        return bool(n)

    def list_documents(self, owner=PUBLIC):
        with self._lock:
            rows = self._db.execute(
                "SELECT id,name,sha,n_chunks,n_tokens,created FROM documents WHERE owner=? ORDER BY created DESC", (owner,)
            ).fetchall()
        return [Document(*r) for r in rows]

    def all_chunks(self, owner=PUBLIC):
        with self._lock:
            rows = self._db.execute(
                "SELECT c.id,c.doc_id,d.name,c.ord,c.heading,c.text,c.tokens FROM chunks c JOIN documents d ON d.id=c.doc_id "
                "WHERE d.owner=? ORDER BY d.created, c.ord", (owner,)
            ).fetchall()
        return [Chunk(*r) for r in rows]

    def _matrix(self):
        with self._lock:
            if self._cache and self._cache[0] == self._ver:
                return self._cache[1:]
            rows = self._db.execute("SELECT c.id, c.emb, d.owner FROM chunks c JOIN documents d ON d.id=c.doc_id").fetchall()
            ids = [r[0] for r in rows]
            owners = np.array([r[2] for r in rows], dtype=object)
            mat = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32).reshape(len(rows), self.dim) if rows else np.zeros((0, self.dim), np.float32)
            self._cache = (self._ver, ids, owners, mat)
            return ids, owners, mat

    def search_dense(self, vec, k, owner=PUBLIC):
        ids, owners, mat = self._matrix()
        if not ids:
            return []
        sims = mat @ vec.astype(np.float32)
        sims = np.where(owners == owner, sims, -np.inf)  # never leave the caller's own library
        top = [i for i in np.argsort(-sims)[:k] if np.isfinite(sims[i])]
        return [(ids[i], float(sims[i])) for i in top]

    # ---- users ----------------------------------------------------------------------------
    def create_user(self, email, pw_hash):
        with self._lock:
            try:
                with self._db:
                    self._db.execute("INSERT INTO users VALUES(?,?,?)", (email, pw_hash, time.time()))
                return True
            except sqlite3.IntegrityError:
                return False

    def get_user(self, email):
        with self._lock:
            r = self._db.execute("SELECT pw_hash FROM users WHERE email=?", (email,)).fetchone()
        return r[0] if r else None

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
            c.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS owner text NOT NULL DEFAULT 'public'")
            c.execute("CREATE INDEX IF NOT EXISTS documents_owner ON documents(owner)")
            c.execute(
                f"""CREATE TABLE IF NOT EXISTS chunks(
                     id text PRIMARY KEY, doc_id text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                     ord int NOT NULL, heading text NOT NULL, text text NOT NULL, tokens int NOT NULL,
                     emb vector({dim}) NOT NULL)"""
            )
            c.execute("CREATE INDEX IF NOT EXISTS chunks_emb ON chunks USING hnsw (emb vector_cosine_ops)")
            c.execute("CREATE TABLE IF NOT EXISTS users(email text PRIMARY KEY, pw_hash text NOT NULL, created double precision NOT NULL)")
        self._ver = 0

    def _conn(self, register: bool = True):
        c = self._psycopg.connect(self._url, autocommit=True)
        if register:
            self._register(c)
        return c

    def add_document(self, name, content, chunks, vectors, owner=PUBLIC):
        sha = content_sha(content, owner)
        with self._conn() as c:
            row = c.execute("SELECT id,name,sha,n_chunks,n_tokens,created FROM documents WHERE sha=%s", (sha,)).fetchone()
            if row:
                return Document(*row), False
            doc = Document(uuid.uuid4().hex[:12], name, sha, len(chunks), sum(x.tokens for x in chunks), time.time())
            with c.transaction():
                c.execute("INSERT INTO documents(id,name,sha,content,n_chunks,n_tokens,created,owner) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
                          (doc.id, doc.name, doc.sha, content, doc.chunks, doc.tokens, doc.created, owner))
                for i, ch in enumerate(chunks):
                    c.execute("INSERT INTO chunks VALUES(%s,%s,%s,%s,%s,%s,%s)",
                              (f"{doc.id}:{ch.ord}", doc.id, ch.ord, ch.heading, ch.text, ch.tokens, vectors[i]))
        self._ver += 1
        return doc, True

    def get_content(self, doc_id, owner=PUBLIC):
        with self._conn() as c:
            r = c.execute("SELECT name, content FROM documents WHERE id=%s AND owner=%s", (doc_id, owner)).fetchone()
        return (r[0], r[1]) if r else None

    def delete_document(self, doc_id, owner=PUBLIC):
        with self._conn() as c:
            n = c.execute("DELETE FROM documents WHERE id=%s AND owner=%s", (doc_id, owner)).rowcount
        if n:
            self._ver += 1
        return bool(n)

    def list_documents(self, owner=PUBLIC):
        with self._conn() as c:
            rows = c.execute("SELECT id,name,sha,n_chunks,n_tokens,created FROM documents WHERE owner=%s ORDER BY created DESC", (owner,)).fetchall()
        return [Document(*r) for r in rows]

    def all_chunks(self, owner=PUBLIC):
        with self._conn() as c:
            rows = c.execute(
                "SELECT c.id,c.doc_id,d.name,c.ord,c.heading,c.text,c.tokens FROM chunks c JOIN documents d ON d.id=c.doc_id "
                "WHERE d.owner=%s ORDER BY d.created, c.ord", (owner,)
            ).fetchall()
        return [Chunk(*r) for r in rows]

    def search_dense(self, vec, k, owner=PUBLIC):
        with self._conn() as c:
            rows = c.execute(
                "SELECT c.id, 1 - (c.emb <=> %s) FROM chunks c JOIN documents d ON d.id=c.doc_id "
                "WHERE d.owner=%s ORDER BY c.emb <=> %s LIMIT %s", (vec, owner, vec, k)
            ).fetchall()
        return [(r[0], float(r[1])) for r in rows]

    def create_user(self, email, pw_hash):
        with self._conn() as c:
            n = c.execute("INSERT INTO users VALUES(%s,%s,%s) ON CONFLICT DO NOTHING", (email, pw_hash, time.time())).rowcount
        return bool(n)

    def get_user(self, email):
        with self._conn() as c:
            r = c.execute("SELECT pw_hash FROM users WHERE email=%s", (email,)).fetchone()
        return r[0] if r else None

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
