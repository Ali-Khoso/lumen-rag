"""Embedding providers.

`HashingEmbedder` is the zero-dependency default: signed feature hashing over stemmed terms, bigrams and
character trigrams. It needs no network or API key, so the app runs anywhere, and it is a lexical-leaning model.
Set EMBEDDINGS=openai or EMBEDDINGS=local for true semantic vectors.
"""
from __future__ import annotations

import math
import zlib
from typing import Protocol

import numpy as np

from .text import terms


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> np.ndarray: ...


class HashingEmbedder:
    name = "hashing-v1"

    def __init__(self, dim: int = 1024):
        self.dim = dim

    def _add(self, vec: np.ndarray, feature: str, weight: float) -> None:
        h = zlib.crc32(feature.encode())
        vec[h % self.dim] += weight if (h >> 31) & 1 else -weight

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            ts = terms(text)
            counts: dict[str, int] = {}
            for t in ts:
                counts[t] = counts.get(t, 0) + 1
            for t, c in counts.items():
                self._add(out[i], "w:" + t, 1.0 + math.log(c))
                if len(t) >= 5:  # character trigrams give typo / morphology tolerance
                    for j in range(len(t) - 2):
                        self._add(out[i], "c:" + t[j : j + 3], 0.25)
            for a, b in zip(ts, ts[1:]):
                self._add(out[i], f"b:{a}_{b}", 0.7)
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        norms[norms == 0] = 1
        return out / norms


class OpenAIEmbedder:
    def __init__(self, model: str, dim: int):
        import os

        import httpx

        self.name = f"openai:{model}"
        self.dim = dim
        self._model = model
        self._client = httpx.Client(
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
            timeout=30,
        )

    def embed(self, texts: list[str]) -> np.ndarray:
        rows: list[list[float]] = []
        for i in range(0, len(texts), 64):
            r = self._client.post(
                "/embeddings",
                json={"model": self._model, "input": texts[i : i + 64], "dimensions": self.dim},
            )
            r.raise_for_status()
            rows += [d["embedding"] for d in r.json()["data"]]
        arr = np.asarray(rows, dtype=np.float32)
        arr /= np.maximum(np.linalg.norm(arr, axis=1, keepdims=True), 1e-9)
        return arr


class LocalEmbedder:
    """Runs a sentence-transformers model on this machine (pip install -r requirements-local.txt)."""

    def __init__(self, model: str):
        from sentence_transformers import SentenceTransformer

        self.name = f"local:{model}"
        self._m = SentenceTransformer(model)
        self.dim = int(self._m.get_sentence_embedding_dimension())

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self._m.encode(texts, normalize_embeddings=True, batch_size=32), dtype=np.float32)


def make_embedder(kind: str, dim: int, model: str) -> Embedder:
    if kind == "local":
        return LocalEmbedder(model)
    if kind == "openai":
        return OpenAIEmbedder(model, dim)
    return HashingEmbedder(dim)
