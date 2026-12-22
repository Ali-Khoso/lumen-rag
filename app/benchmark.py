"""Retrieval benchmark: compares four retrieval setups on eval/benchmark.jsonl and writes docs/benchmark.md.

    python -m app.benchmark          # prints the table and rewrites docs/benchmark.md

The corpus is samples/*.md plus eval/corpus/*.md (8 documents). Questions are written by the author:
direct questions, paraphrases (synonyms, typos, lower case), and questions the documents cannot answer.
"""
from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from .config import load_settings
from .pipeline import Engine
from .rerank import FeatureReranker
from .retrieval import Retriever

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Setup:
    name: str
    mode: str
    synonyms: bool
    rerank: bool
    note: str


SETUPS = [
    Setup("BM25 only", "bm25", False, False, "keyword search"),
    Setup("Dense only", "dense", False, False, "hashing vectors"),
    Setup("Hybrid (RRF)", "hybrid", False, False, "BM25 + dense, fused"),
    Setup("Lumen (full)", "hybrid", True, True, "hybrid + synonyms + reranker"),
]


def build_engine(tmp: str) -> Engine:
    engine = Engine(replace(load_settings(), data_dir=Path(tmp), database_url=None, llm_provider="extractive"))
    for folder in ("samples", "eval/corpus"):
        for p in sorted((ROOT / folder).glob("*.md")):
            engine.ingest(p.name, p.read_text())
    return engine


def evaluate(engine: Engine, setup: Setup, rows: list[dict], min_conf: float) -> dict[str, float]:
    r = Retriever(engine.store, engine.embedder, 5, FeatureReranker() if setup.rerank else None, use_synonyms=setup.synonyms)
    h1 = h3 = mrr = n_ans = refused_ok = n_unans = answered_ok = 0.0
    for row in rows:
        res = r.retrieve(row["q"], mode=setup.mode)
        grounded = bool(res.chunks) and res.confidence >= min_conf
        names = [c.doc_name for c in res.chunks]
        if row["doc"] is None:
            n_unans += 1
            refused_ok += not grounded
        else:
            n_ans += 1
            answered_ok += grounded
            if row["doc"] in names:
                rank = names.index(row["doc"]) + 1
                h1 += rank == 1
                h3 += rank <= 3
                mrr += 1 / rank
    return {"hit@1": h1 / n_ans, "hit@3": h3 / n_ans, "mrr": mrr / n_ans,
            "answers_when_it_should": answered_ok / n_ans, "refuses_when_it_should": refused_ok / n_unans}


def run() -> tuple[list[tuple[Setup, dict[str, float]]], int, int, int]:
    rows = [json.loads(line) for line in (ROOT / "eval" / "benchmark.jsonl").read_text().splitlines() if line.strip()]
    with tempfile.TemporaryDirectory() as tmp:
        engine = build_engine(tmp)
        min_conf = engine.s.min_confidence
        results = [(s, evaluate(engine, s, rows, min_conf)) for s in SETUPS]
        n_docs = len(engine.store.list_documents())
    return results, len(rows), sum(r["doc"] is None for r in rows), n_docs


def to_markdown(results, n_q: int, n_unans: int, n_docs: int) -> str:
    head = "| Setup | hit@1 | hit@3 | MRR | answers when it should | refuses when it should |\n|---|---|---|---|---|---|\n"
    body = "".join(
        f"| **{s.name}** — {s.note} | {m['hit@1']:.0%} | {m['hit@3']:.0%} | {m['mrr']:.2f} | {m['answers_when_it_should']:.0%} | {m['refuses_when_it_should']:.0%} |\n"
        for s, m in results
    )
    return (
        f"# Retrieval benchmark\n\n{n_q} questions ({n_q - n_unans} answerable, {n_unans} unanswerable) over {n_docs} documents, "
        "offline hashing embeddings. Written by the author, so use it to compare setups, not as an external benchmark.\n\n"
        f"{head}{body}\n*Regenerate with `python -m app.benchmark`.*\n"
    )


def main() -> int:
    results, n_q, n_un, n_docs = run()
    md = to_markdown(results, n_q, n_un, n_docs)
    print(md)
    if "--no-write" not in sys.argv:
        (ROOT / "docs" / "benchmark.md").write_text(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
