"""Second-stage rerankers. FeatureReranker is offline and deterministic; CrossEncoderReranker needs
`pip install sentence-transformers` (see requirements-local.txt) and downloads its model on first use."""
from __future__ import annotations

import math
from typing import Protocol

from .store import Chunk
from .synonyms import synonyms_of
from .text import terms


class Reranker(Protocol):
    name: str

    def score(self, query: str, query_terms: list[str], chunks: list[Chunk]) -> list[float]: ...


class FeatureReranker:
    """Scores each candidate on four signals in [0,1]: term coverage (synonym-aware), adjacent query pairs,
    proximity of matched terms, and overlap with the section heading."""

    name = "feature"

    def score(self, query, query_terms, chunks):
        qs = list(dict.fromkeys(query_terms))
        out = []
        for c in chunks:
            seq = terms(c.text)
            have = set(seq)
            hseq = set(terms(c.heading))
            matched = {t for t in qs if t in have or any(s in have for s in synonyms_of(t))}
            cov = len(matched) / len(qs) if qs else 0.0

            pairs = list(zip(query_terms, query_terms[1:]))
            adj = set(zip(seq, seq[1:]))
            pair = sum(1 for p in pairs if p in adj) / len(pairs) if pairs else 0.0

            best = 0
            pos = [i for i, t in enumerate(seq) if t in matched or any(t in synonyms_of(m) for m in matched)]
            lo = 0
            for hi in range(len(pos)):
                while pos[hi] - pos[lo] > 24:
                    lo += 1
                best = max(best, hi - lo + 1)
            prox = min(1.0, best / max(1, len(qs)))

            head = len(hseq & set(qs)) / len(qs) if qs else 0.0
            out.append(0.5 * cov + 0.15 * pair + 0.25 * prox + 0.10 * head)
        return out


class CrossEncoderReranker:
    name = "cross-encoder"

    def __init__(self, model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"):
        from sentence_transformers import CrossEncoder

        self._model = CrossEncoder(model)

    def score(self, query, query_terms, chunks):
        raw = self._model.predict([(query, c.heading + ". " + c.text) for c in chunks])
        return [1 / (1 + math.exp(-float(x))) for x in raw]


def make_reranker(kind: str) -> Reranker | None:
    if kind == "none":
        return None
    if kind == "cross-encoder":
        return CrossEncoderReranker()
    return FeatureReranker()
