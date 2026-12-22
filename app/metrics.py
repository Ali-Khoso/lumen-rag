"""In-process metrics with a Prometheus text exposition (no client library needed)."""
from __future__ import annotations

import threading
from collections import defaultdict

BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)


class Histogram:
    def __init__(self) -> None:
        self.counts = [0] * len(BUCKETS)
        self.total = 0
        self.sum = 0.0

    def observe(self, seconds: float) -> None:
        self.total += 1
        self.sum += seconds
        for i, b in enumerate(BUCKETS):
            if seconds <= b:
                self.counts[i] += 1

    def lines(self, name: str, help_: str) -> list[str]:
        out = [f"# HELP {name} {help_}", f"# TYPE {name} histogram"]
        out += [f'{name}_bucket{{le="{b}"}} {c}' for b, c in zip(BUCKETS, self.counts)]
        out += [f'{name}_bucket{{le="+Inf"}} {self.total}', f"{name}_sum {self.sum:.6f}", f"{name}_count {self.total}"]
        return out


class Metrics:
    def __init__(self, price_in_per_mtok: float = 0.0, price_out_per_mtok: float = 0.0):
        self._lock = threading.Lock()
        self.questions: dict[str, int] = defaultdict(int)      # outcome -> count
        self.tokens: dict[str, int] = defaultdict(int)         # kind -> tokens
        self.feedback: dict[str, int] = defaultdict(int)
        self.ingested = 0
        self.cost_usd = 0.0
        self.price_in, self.price_out = price_in_per_mtok, price_out_per_mtok
        self.latency = Histogram()
        self.retrieval = Histogram()

    def record_question(self, *, grounded: bool, degraded: bool, model: str, tokens: dict[str, int], total_ms: float, retrieval_ms: float) -> None:
        outcome = "degraded" if degraded else ("grounded" if grounded else "abstained")
        prompt_tokens = tokens.get("system", 0) + tokens.get("history", 0) + tokens.get("context", 0) + tokens.get("question", 0)
        with self._lock:
            self.questions[outcome] += 1
            self.latency.observe(total_ms / 1000)
            self.retrieval.observe(retrieval_ms / 1000)
            if grounded and model != "extractive":  # only model calls cost tokens
                self.tokens["prompt"] += prompt_tokens
                self.tokens["completion"] += tokens.get("answer", 0)
                self.cost_usd += prompt_tokens * self.price_in / 1e6 + tokens.get("answer", 0) * self.price_out / 1e6

    def record_ingest(self) -> None:
        with self._lock:
            self.ingested += 1

    def record_feedback(self, rating: str) -> None:
        with self._lock:
            self.feedback[rating] += 1

    def snapshot(self) -> dict:
        with self._lock:
            n = sum(self.questions.values())
            return {
                "questions": n, "grounded": self.questions["grounded"], "abstained": self.questions["abstained"],
                "degraded": self.questions["degraded"], "ingested": self.ingested,
                "avg_ms": round(self.latency.sum / self.latency.total * 1000) if self.latency.total else None,
                "tokens": dict(self.tokens), "est_cost_usd": round(self.cost_usd, 6), "feedback": dict(self.feedback),
            }

    def prometheus(self) -> str:
        with self._lock:
            out = ["# HELP lumen_questions_total Questions answered, by outcome.", "# TYPE lumen_questions_total counter"]
            for o in ("grounded", "abstained", "degraded"):
                out.append(f'lumen_questions_total{{outcome="{o}"}} {self.questions[o]}')
            out += ["# HELP lumen_documents_ingested_total Documents added.", "# TYPE lumen_documents_ingested_total counter",
                    f"lumen_documents_ingested_total {self.ingested}",
                    "# HELP lumen_llm_tokens_total Tokens sent to and received from the model.", "# TYPE lumen_llm_tokens_total counter"]
            for k in ("prompt", "completion"):
                out.append(f'lumen_llm_tokens_total{{kind="{k}"}} {self.tokens[k]}')
            out += ["# HELP lumen_llm_cost_usd_total Estimated model spend (needs PRICE_IN_PER_MTOK / PRICE_OUT_PER_MTOK).",
                    "# TYPE lumen_llm_cost_usd_total counter", f"lumen_llm_cost_usd_total {self.cost_usd:.6f}",
                    "# HELP lumen_feedback_total User ratings of answers.", "# TYPE lumen_feedback_total counter"]
            for r in ("up", "down"):
                out.append(f'lumen_feedback_total{{rating="{r}"}} {self.feedback[r]}')
            out += self.latency.lines("lumen_answer_seconds", "End-to-end answer latency.")
            out += self.retrieval.lines("lumen_retrieval_seconds", "Retrieval latency.")
        return "\n".join(out) + "\n"
