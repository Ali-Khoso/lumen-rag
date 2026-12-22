"""The RAG engine: ingestion and question answering, wired from the building blocks."""
from __future__ import annotations

import io
import logging
import re
import time
from collections.abc import Iterator

from .chunking import chunk_text
from .config import Settings
from .context import build_prompt
from .embeddings import make_embedder
from .evidence import find_evidence
from .metrics import Metrics
from .llm import ABSTAIN, ExtractiveGenerator, make_generator, verify_citations
from .rerank import make_reranker
from .retrieval import Retriever
from .store import PUBLIC, Document, make_store
from .text import count_tokens, redact, terms

log = logging.getLogger("lumen")
_FOLLOW_UP = re.compile(r"^(and|also|what about|how about|what else)\b|\b(it|its|they|them|that|those|this|these)\b", re.I)


class IngestError(ValueError):
    pass


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith((".txt", ".md", ".markdown")):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode("latin-1")
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            return "\n\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception as e:  # corrupt or encrypted file
            raise IngestError(f"Couldn't read this PDF ({type(e).__name__}).") from e
    raise IngestError("Unsupported file type. Use .txt, .md or .pdf.")


class Engine:
    def __init__(self, settings: Settings):
        self.s = settings
        self.embedder = make_embedder(settings.embeddings, settings.embed_dim, settings.embed_model)
        self.store = make_store(settings.database_url, settings.data_dir, self.embedder.dim)
        self.retriever = Retriever(self.store, self.embedder, settings.top_k, make_reranker(settings.reranker))
        self.generator = make_generator(settings.llm_provider, settings.llm_model)
        self.fallback = ExtractiveGenerator()
        self.metrics = Metrics(settings.price_in_per_mtok, settings.price_out_per_mtok)

    # ---- ingestion -------------------------------------------------------------------------
    def ingest(self, name: str, content: str, owner: str = PUBLIC) -> tuple[Document, bool]:
        content = re.sub(r"[ \t]+\n", "\n", content.replace("\x00", "")).strip()
        if len(terms(content)) < 5:
            raise IngestError("This document has no readable text.")
        chunks = chunk_text(content, self.s.chunk_tokens, self.s.chunk_overlap)
        vectors = self.embedder.embed([c.heading + "\n" + c.text for c in chunks])
        doc, created = self.store.add_document(name, content, chunks, vectors, owner)
        if created:
            self.metrics.record_ingest()
        return doc, created

    # ---- question answering ----------------------------------------------------------------
    def _retrieval_query(self, question: str, history: list[dict]) -> str:
        prev = [t["content"] for t in history if t["role"] == "user"]
        if prev and (len(terms(question)) <= 2 or (len(terms(question)) <= 6 and _FOLLOW_UP.search(question.strip()))):
            return prev[-1] + " " + question
        return question

    def answer_events(self, question: str, history: list[dict], owner: str = PUBLIC) -> Iterator[tuple[str, dict]]:
        t0 = time.perf_counter()
        yield "status", {"stage": "retrieving"}
        ret = self.retriever.retrieve(self._retrieval_query(question, history), owner=owner)
        grounded = bool(ret.chunks) and ret.confidence >= self.s.min_confidence
        t_ret = time.perf_counter()

        prompt = build_prompt(question, history, ret.chunks, self.s.context_budget, self.s.history_budget)
        sources = [
            {"n": i, "doc_id": c.doc_id, "doc": c.doc_name, "section": c.heading, "text": c.text, "scores": c.scores}
            for i, c in enumerate(prompt.used_chunks, start=1)
        ]
        yield "sources", {"sources": sources, "confidence": ret.confidence, "grounded": grounded}

        text, degraded, model = "", False, self.generator.name
        if not grounded:
            text = ABSTAIN
            yield "token", {"t": text}
        else:
            yield "status", {"stage": "answering"}
            try:
                for delta in self.generator.stream(question, prompt, ret.index, ret.query_terms):
                    text += delta
                    yield "token", {"t": delta}
            except Exception as e:  # provider outage, rate limit, bad key: degrade gracefully
                log.warning("generator failed, falling back: %s", type(e).__name__)
                degraded, model = True, self.fallback.name
                text = ""
                yield "reset", {}
                for delta in self.fallback.stream(question, prompt, ret.index, ret.query_terms):
                    text += delta
                    yield "token", {"t": delta}

        clean, cited = verify_citations(text, len(prompt.used_chunks))
        t1 = time.perf_counter()
        log.info(
            "q=%r grounded=%s conf=%.2f chunks=%d model=%s ms=%d",
            redact(question)[:120], grounded, ret.confidence, len(prompt.used_chunks), model, (t1 - t0) * 1000,
        )
        tokens = {**prompt.tokens, "answer": count_tokens(clean)}
        self.metrics.record_question(grounded=grounded, degraded=degraded, model=model, tokens=tokens,
                                     total_ms=(t1 - t0) * 1000, retrieval_ms=(t_ret - t0) * 1000)
        yield "done", {
            "answer": clean.strip(),
            "cited": cited,
            "evidence": find_evidence(clean, sources) if grounded else {},
            "grounded": grounded,
            "degraded": degraded,
            "model": model,
            "confidence": ret.confidence,
            "tokens": tokens,
            "latency_ms": {"retrieval": round((t_ret - t0) * 1000), "total": round((t1 - t0) * 1000)},
        }

    def answer(self, question: str, history: list[dict] | None = None, owner: str = PUBLIC) -> dict:
        done, sources = {}, []
        for ev, data in self.answer_events(question, history or [], owner):
            if ev == "sources":
                sources = data["sources"]
            elif ev == "done":
                done = data
        return {**done, "sources": sources}
