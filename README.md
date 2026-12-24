# Lumen — production-style RAG with FastAPI

Ask questions about your own documents and get **cited answers that stream live**, or an honest *"I couldn't find that"* when the documents don't cover it. Built with **FastAPI**, hybrid retrieval, token budgeting, an evaluation suite that gates CI, and an Apple-style UI.

[![Watch the 30-second demo (with voice-over)](docs/demo-poster.png)](demo/lumen-rag-demo.mp4)

▶ **Click the image to watch the 30-second demo** (voice-over included).

<p align="center">
  <img src="docs/screenshot-light.png" width="49%" alt="Lumen in light mode">
  <img src="docs/screenshot-dark.png" width="49%" alt="Lumen in dark mode">
</p>

## Download the project

**Clone it with Git:**

```bash
git clone https://github.com/Ali-Khoso/lumen-rag.git
cd lumen-rag
```

**Or download it without Git:** click the green **Code** button at the top of this page, choose **Download ZIP**, extract it and open the `lumen-rag-main` folder.


## Run it in 30 seconds

You need Python 3.12 or newer. Run these inside the project folder:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:create_app --factory --port 8000
# open http://localhost:8000 and click “Try with a sample library”
```

No API key is needed. By default Lumen runs **offline** with a deterministic extractive answerer, so the whole app, the tests and the eval run anywhere.
For real LLM answers, set `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` (the provider is picked automatically), then restart.

**Production-like stack** (Postgres + pgvector):

```bash
docker compose up --build        # API on :8000, pgvector on the internal network
```

## What makes it "production-grade"

| Concern | What Lumen does |
|---|---|
| **Retrieval quality** | Hybrid search: dense vectors + BM25, merged with Reciprocal Rank Fusion, re-ranked on term coverage, adjacency, proximity and headings, diversified with MMR, then a relevance floor so weak passages never reach the model. A built-in synonym lexicon (vacation ≈ leave ≈ PTO, salary ≈ pay) closes most of the vocabulary gap offline |
| **Context windows** | `context.py` budgets tokens per prompt (system / history / retrieved context / question). Oldest history is dropped first; the last passage is truncated rather than discarded |
| **Hallucination control** | Answers are grounded or refused: a coverage score (idf-weighted share of the question found in the best passage) must clear `MIN_CONFIDENCE`. Citations are verified server-side; markers pointing at non-existent sources are stripped |
| **Prompt injection** | Retrieved text is wrapped in `<source>` tags and declared untrusted data in the system prompt; covered by a test |
| **Reliability** | Provider failure falls back to the extractive engine (`degraded: true`) instead of erroring; idempotent ingestion (same content is never stored twice); request IDs and `Server-Timing` on every response |
| **Security** | Optional bearer `API_KEY`, per-client rate limiting, upload size and type validation, PII/secret redaction in logs, no secrets in code |
| **Evaluation** | `python -m app.evaluate` measures hit@5, MRR, answer correctness, citation correctness and abstention on a labelled set, and **fails CI below the gates** |
| **Storage** | SQLite for zero-setup, Postgres + pgvector (HNSW, cosine) when `DATABASE_URL` is set. Same interface, tested against both |
| **Accounts** | `AUTH_MODE=accounts` adds sign-up and sign-in (PBKDF2-SHA256, signed 7-day tokens). Each user gets a private library, enforced in the SQL layer on both SQLite and pgvector, so one user can never retrieve another's passages |
| **Observability** | Prometheus `/metrics` (outcomes, latency histograms, token totals, estimated cost), structured logs per question, `/api/status`, `/healthz`, `/readyz` |
| **Feedback loop** | Thumbs up/down under every answer, stored with PII redacted; `/api/feedback/summary` lists recent downvotes to turn into eval questions |
| **Verifiable answers** | Each cited source card highlights the exact sentence the answer relied on, found by matching each claim to the source sentence it shares the most content words with. Works for paraphrasing LLMs as well as the extractive engine |

### Retrieval benchmark (48 questions over 8 documents)

| Setup | hit@1 | MRR | answers when it should | refuses when it should |
|---|---|---|---|---|
| BM25 only | 98% | 0.97 | 72% | 88% |
| Dense only (hashing) | 92% | 0.95 | 82% | 88% |
| Hybrid (RRF) | 92% | 0.95 | 82% | 88% |
| **Lumen (full)** | **98%** | **0.98** | **92%** | 88% |

12 of the 40 answerable questions are paraphrases, synonyms or typos, which is where the plain keyword search loses most. Details and regeneration command: [`docs/benchmark.md`](docs/benchmark.md). The one miss on unanswerable questions is documented: "How many employees does the company have?" uses only words that appear in the corpus, so a keyword-based confidence score cannot tell that the number is absent.

### Evaluation (21 questions over 5 documents, offline engine)

```
hit@5       100.0%   gate ≥ 90%
mrr         100.0%   gate ≥ 80%
answer_ok   100.0%   gate ≥ 85%
cite_ok     100.0%   gate ≥ 90%
abstain_ok  100.0%   gate ≥ 90%   (4 of the 21 questions are unanswerable on purpose)
```

The set is small and written by the author, so treat it as a regression guard, not a benchmark. Add your own questions to `eval/dataset.jsonl`.

## Architecture

```
Browser (static/)  ──SSE──▶  FastAPI (app/main.py)
                               │  auth · rate limit · request id
                               ▼
                         Engine (pipeline.py)
        ingest:  extract → chunk (headings, ~180 tok, overlap) → embed → store
        answer:  retrieve ─▶ budget prompt ─▶ generate (stream) ─▶ verify citations
                    │                              │
        dense (store) + BM25 → RRF → MMR     extractive | Anthropic | OpenAI
```

| File | Role |
|---|---|
| `app/chunking.py` | Heading-aware, sentence-packed chunks with token overlap |
| `app/embeddings.py` | Offline hashing embedder (word, bigram, char-trigram features) or OpenAI embeddings |
| `app/store.py` | `SQLiteStore` and `PgVectorStore` |
| `app/retrieval.py` | BM25, RRF, MMR, grounding confidence |
| `app/context.py` | Token budgets and the prompt |
| `app/llm.py` | Generators + citation verification |
| `app/evaluate.py` | Metrics and CI gates |

## API

| Method | Path | |
|---|---|---|
| `POST` | `/api/chat/stream` | Server-Sent Events: `status`, `sources`, `token`, `done` |
| `POST` | `/api/chat` | Same pipeline, one JSON response |
| `GET` `POST` | `/api/documents` | List / upload (`.txt .md .pdf`) |
| `POST` | `/api/documents/text` | Add raw text |
| `GET` `DELETE` | `/api/documents/{id}` | Read / remove |
| `POST` | `/api/samples` | Load the bundled sample library |
| `POST` | `/api/auth/signup` `/api/auth/login` | Accounts mode: returns a token. `GET /api/auth/me` for the current user |
| `POST` | `/api/feedback` | Rate an answer (`up` / `down`, optional comment) |
| `GET` | `/api/feedback/summary` | Counts, satisfaction, recent downvotes |
| `GET` | `/metrics` | Prometheus text format (needs `API_KEY` if set) |
| `GET` | `/api/status` | Engine, store, counters |

Interactive docs at `/docs`.

```bash
curl -s localhost:8000/api/chat -H 'content-type: application/json' \
  -d '{"question":"What is the home office stipend?"}' | jq '{answer, cited, confidence}'
```

## Configuration

| Variable | Default | |
|---|---|---|
| `LLM_PROVIDER` | auto (`anthropic` / `openai` if a key is set, else `extractive`) | |
| `LLM_MODEL` | provider default | |
| `EMBEDDINGS` | `hashing` | `openai` or `local` (sentence-transformers, `pip install -r requirements-local.txt`) for semantic vectors |
| `RERANKER` | `feature` | `cross-encoder` (needs the local requirements) or `none` |
| `AUTH_MODE` | `none` | `accounts` for per-user libraries; set `SECRET_KEY` so tokens survive restarts and multiple workers |
| `PRICE_IN_PER_MTOK` / `PRICE_OUT_PER_MTOK` | 0 | model prices, so `/metrics` can estimate spend |
| `DATABASE_URL` | – | enables pgvector |
| `API_KEY` | – | protects `/api/*` |
| `CHUNK_TOKENS` / `CHUNK_OVERLAP` | 180 / 30 | |
| `TOP_K` / `CONTEXT_BUDGET` | 5 / 1400 | passages / tokens |
| `MIN_CONFIDENCE` | 0.35 | abstain below this |
| `RATE_LIMIT_PER_MIN` | 60 | per client |

## The UI

Designed to Apple's Human Interface Guidelines and classic usability heuristics:

- **Visibility of system status:** staged progress ("Searching documents → Reading sources → Writing answer"), a streaming caret, confidence and latency under every answer
- **User control and freedom:** a Stop button and `Esc` while answering; deleting a document is always undoable
- **Recognition over recall:** suggested questions, clickable citation chips that jump to and highlight the source card
- **Error prevention and recovery:** friendly refusal state with a *Rephrase* action; failed requests put your question back in the box
- **Accessibility:** WCAG AA colour contrast, 44 pt touch targets, visible focus rings, skip link, landmarks, screen-reader announcements (streaming text is not read token by token), full keyboard use (`/` focuses, `Return` sends), `prefers-reduced-motion`, `prefers-contrast`
- **Apple look and feel:** system font stack (SF Pro on Apple devices), translucent blurred materials, continuous rounded corners, spring-like easing, automatic light and dark mode, responsive down to phone width

## Development

```bash
pip install -r requirements-dev.txt
pytest -q                     # 50 tests (52 with Postgres): units, API, accounts, retrieval, benchmark, metrics, evidence
python -m app.evaluate        # retrieval quality gates
python -m app.benchmark       # compare retrieval setups, rewrites docs/benchmark.md
TEST_DATABASE_URL=postgresql://lumen:lumen@localhost:5432/lumen pytest tests/test_pgvector.py
python demo/record.py http://localhost:8000   # re-record the demo video (empty library, Playwright + ffmpeg)
python demo/narrate.py                        # add the voice-over (offline Festival voice)
```

CI (`.github/workflows/ci.yml`) runs the tests, a real pgvector service container, the quality gate, the benchmark, and a Docker build.

## Known limitations

- The offline embedder is **lexical-leaning**. Synonyms are covered by a hand-written lexicon (`app/synonyms.py`), which helps on common office vocabulary but is not real semantics. Use `EMBEDDINGS=openai` or `local` for that. The local embedder and cross-encoder reranker are implemented but not exercised by the test suite, because the models need a download.
- The confidence gate is tuned on the sample library; re-tune `MIN_CONFIDENCE` with your own eval set. Questions whose words all exist in the corpus but whose answer does not (see the benchmark note) can still sneak through.
- The rate limiter and BM25 index live in process memory. Behind several workers, use a shared limiter (e.g. Redis) and rebuild the index per worker.
- The Anthropic and OpenAI generators are small and follow the public streaming APIs, but were not exercised against the live services in this repo's tests.

## License

MIT
