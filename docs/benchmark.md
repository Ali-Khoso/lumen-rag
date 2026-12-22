# Retrieval benchmark

48 questions (40 answerable, 8 unanswerable) over 8 documents, offline hashing embeddings. Written by the author, so use it to compare setups, not as an external benchmark.

| Setup | hit@1 | hit@3 | MRR | answers when it should | refuses when it should |
|---|---|---|---|---|---|
| **BM25 only** — keyword search | 98% | 98% | 0.97 | 72% | 88% |
| **Dense only** — hashing vectors | 92% | 98% | 0.95 | 82% | 88% |
| **Hybrid (RRF)** — BM25 + dense, fused | 92% | 98% | 0.95 | 82% | 88% |
| **Lumen (full)** — hybrid + synonyms + reranker | 98% | 98% | 0.98 | 92% | 88% |

*Regenerate with `python -m app.benchmark`.*
