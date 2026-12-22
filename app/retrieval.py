"""Hybrid retrieval: dense vectors + BM25 (both synonym-aware), fused with Reciprocal Rank Fusion, reranked,
diversified with MMR, and scored for grounding so the app can abstain instead of guessing."""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

import numpy as np

from .embeddings import Embedder
from .rerank import Reranker
from .store import PUBLIC, Chunk, Store
from .synonyms import expand, synonyms_of
from .text import idf, terms


class BM25Index:
    def __init__(self, chunks: list[Chunk], k1: float = 1.4, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.tf = [Counter(terms(c.heading + " " + c.text)) for c in chunks]
        self.len = np.array([sum(t.values()) for t in self.tf], dtype=np.float32)
        self.avg = float(self.len.mean()) if len(chunks) else 1.0
        df: Counter[str] = Counter()
        for t in self.tf:
            df.update(t.keys())
        self.n = len(chunks)
        self.df = df
        self.idf = {t: idf(d, self.n) for t, d in df.items()}
        self.max_idf = idf(0, self.n) if self.n else 1.0  # weight for terms the corpus has never seen

    def term_idf(self, t: str) -> float:
        return self.idf.get(t, self.max_idf)

    def scores(self, query_terms: list[str]) -> np.ndarray:
        s = np.zeros(self.n, dtype=np.float32)
        for t in set(query_terms):
            w = self.idf.get(t)
            if w is None:
                continue
            for i, tf in enumerate(self.tf):
                f = tf.get(t)
                if f:
                    s[i] += w * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return s

    def covers(self, term: str, idx: int, synonyms: bool = True) -> bool:
        tf = self.tf[idx]
        return term in tf or (synonyms and any(s in tf for s in synonyms_of(term)))

    def coverage(self, query_terms: list[str], idx: int, synonyms: bool = True) -> float:
        """Share of the query's information (idf-weighted) found in chunk idx."""
        qs = set(query_terms)
        total = sum(self.term_idf(t) for t in qs)
        if total == 0:
            return 0.0
        return sum(self.term_idf(t) for t in qs if self.covers(t, idx, synonyms)) / total


@dataclass
class Retrieval:
    chunks: list[Chunk]
    confidence: float
    query_terms: list[str]
    index: BM25Index


class Retriever:
    def __init__(self, store: Store, embedder: Embedder, k: int = 5, reranker: Reranker | None = None, use_synonyms: bool = True):
        self.store, self.embedder, self.k = store, embedder, k
        self.reranker, self.use_synonyms = reranker, use_synonyms
        self._indexes: dict[str, tuple[int, BM25Index, dict[str, int]]] = {}

    def _index(self, owner: str) -> tuple[BM25Index, dict[str, int]]:
        """One BM25 index per library, rebuilt only when the store changes."""
        cached = self._indexes.get(owner)
        if cached is None or cached[0] != self.store.version():
            idx = BM25Index(self.store.all_chunks(owner))
            cached = (self.store.version(), idx, {c.id: i for i, c in enumerate(idx.chunks)})
            self._indexes[owner] = cached
        return cached[1], cached[2]

    def retrieve(self, query: str, k: int | None = None, mode: str = "hybrid", owner: str = PUBLIC) -> Retrieval:
        """mode: hybrid (default) | bm25 | dense — the single-signal modes exist for benchmarking."""
        k = k or self.k
        idx, by_id = self._index(owner)
        qt = terms(query)
        if not idx.chunks or not qt:
            return Retrieval([], 0.0, qt, idx)
        extra = expand(qt) if self.use_synonyms else []

        dense: list[tuple[str, float]] = []
        if mode in ("hybrid", "dense"):
            qvec = self.embedder.embed([query + (" " + " ".join(extra) if extra else "")])[0]
            dense = self.store.search_dense(qvec, 20, owner)
        dense_score = dict(dense)
        bm = idx.scores(qt) + (0.6 * idx.scores(extra) if extra else 0)
        bm_order = [int(i) for i in np.argsort(-bm)[:20] if bm[i] > 0] if mode in ("hybrid", "bm25") else []

        fused: dict[str, float] = {}
        for rank, (cid, _) in enumerate(dense):
            fused[cid] = fused.get(cid, 0) + 1 / (60 + rank)
        for rank, i in enumerate(bm_order):
            cid = idx.chunks[i].id
            fused[cid] = fused.get(cid, 0) + 1 / (60 + rank)
        ranked = sorted(fused, key=fused.get, reverse=True)[:12]
        cand = [idx.chunks[by_id[c]] for c in ranked if c in by_id]
        if not cand:
            return Retrieval([], 0.0, qt, idx)

        # second stage: rerank the shortlist, blended with the first-stage fusion score
        top = max(fused[c.id] for c in cand)
        rel = {c.id: fused[c.id] / top for c in cand}
        rr: dict[str, float] = {}
        if self.reranker and mode == "hybrid":
            for c, r in zip(cand, self.reranker.score(query, qt, cand)):
                rr[c.id] = r
                rel[c.id] = 0.4 * rel[c.id] + 0.6 * r

        # MMR keeps the final context diverse (no near-duplicate chunks)
        vecs = self.embedder.embed([c.text for c in cand])
        chosen: list[int] = []
        while len(chosen) < min(k, len(cand)):
            best, best_val = -1, -math.inf
            for j in range(len(cand)):
                if j in chosen:
                    continue
                red = max((float(vecs[j] @ vecs[c]) for c in chosen), default=0.0)
                val = 0.75 * rel[cand[j].id] - 0.25 * red
                if val > best_val:
                    best, best_val = j, val
            chosen.append(best)
        out = [cand[j] for j in chosen]

        bm_max = float(bm.max()) or 1.0
        for c in out:
            i = by_id[c.id]
            c.scores = {
                "dense": round(dense_score.get(c.id, 0.0), 4),
                "bm25": round(float(bm[i]) / bm_max, 4),
                "coverage": round(idx.coverage(qt, i, self.use_synonyms), 4),
                "rerank": round(rr.get(c.id, 0.0), 4),
                "fused": round(fused[c.id] * 60 / 2, 4),
            }
        # relevance floor: don't hand the model (or the user) passages that barely touch the question
        best_cov = max((c.scores["coverage"] for c in out), default=0.0)
        kept = [c for c in out if c.scores["coverage"] >= max(0.15, 0.4 * best_cov)]
        out = kept or out[:1]
        return Retrieval(out, self._confidence(out, qt, idx), qt, idx)

    def _confidence(self, chunks: list[Chunk], qt: list[str], idx: BM25Index) -> float:
        """Grounding score in [0,1]: how much of the question the best chunk covers, discounted by the share of
        the question made of words the whole corpus never mentions (e.g. 'CEO' in a handbook without one)."""
        if not chunks:
            return 0.0
        best = max(chunks, key=lambda c: c.scores["coverage"])
        base = 0.8 * best.scores["coverage"] + 0.2 * min(1.0, max(best.scores["dense"], 0) / 0.5)
        qs = set(qt)
        unseen = [t for t in qs if t not in idx.df and not (self.use_synonyms and any(s in idx.df for s in synonyms_of(t)))]
        total = sum(idx.term_idf(t) for t in qs) or 1.0
        share = sum(idx.max_idf for _ in unseen) / total
        return round(base * (1 - 0.6 * share), 4)
