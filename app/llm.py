"""Answer generators. The offline extractive generator needs no API key; Anthropic/OpenAI stream real LLM text.
Every generator yields text deltas. Citations are verified afterwards, whatever produced the text."""
from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator

import httpx

from .context import Prompt
from .retrieval import BM25Index
from .synonyms import expand
from .text import sentences, terms

CITE = re.compile(r"\[(\d+)\]")
ABSTAIN = "I couldn't find that in your documents. Try rephrasing, or add a document that covers it."


class ExtractiveGenerator:
    """Builds an answer from the best-matching sentences of the retrieved sources, each cited. Deterministic."""

    name = "extractive"

    def __init__(self, max_sentences: int = 3):
        self.max_sentences = max_sentences

    def stream(self, question: str, prompt: Prompt, index: BM25Index, query_terms: list[str]) -> Iterator[str]:
        scored: list[tuple[float, int, int, str]] = []
        qs = set(query_terms)
        syn = set(expand(query_terms))
        for n, chunk in enumerate(prompt.used_chunks, start=1):
            for pos, s in enumerate(sentences(chunk.text)):
                st = set(terms(s))
                if len(st) < 3:
                    continue
                weight = sum(index.term_idf(t) for t in qs & st) + 0.6 * sum(index.term_idf(t) for t in syn & st) * 0.5
                if weight > 0:
                    # prefer rank-1 chunks slightly, and sentences that are not too long
                    scored.append((weight / (1 + 0.04 * max(0, len(s.split()) - 30)) * (1 - 0.04 * (n - 1)), n, pos, s))
        if not scored:
            yield ABSTAIN
            return
        scored.sort(reverse=True)
        floor = scored[0][0] * 0.55  # drop sentences that only touch the question in passing
        picked = sorted([x for x in scored[: self.max_sentences] if x[0] >= floor], key=lambda x: (x[1], x[2]))
        text = " ".join(f"{s.strip()} [{n}]" for _, n, _, s in picked)
        for word in re.findall(r"\S+\s*", text):
            yield word


def _sse_lines(resp: httpx.Response) -> Iterator[dict]:
    for line in resp.iter_lines():
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload and payload != "[DONE]":
                yield json.loads(payload)


class AnthropicGenerator:
    def __init__(self, model: str):
        self.name = f"anthropic:{model}"
        self.model = model
        self.client = httpx.Client(
            base_url=os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com"),
            headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
            timeout=httpx.Timeout(60, connect=10),
        )

    def stream(self, question: str, prompt: Prompt, index, query_terms) -> Iterator[str]:
        body = {"model": self.model, "max_tokens": 600, "temperature": 0, "stream": True,
                "system": prompt.system, "messages": prompt.messages}
        with self.client.stream("POST", "/v1/messages", json=body) as r:
            r.raise_for_status()
            for ev in _sse_lines(r):
                if ev.get("type") == "content_block_delta" and ev["delta"].get("type") == "text_delta":
                    yield ev["delta"]["text"]


class OpenAIGenerator:
    def __init__(self, model: str):
        self.name = f"openai:{model}"
        self.model = model
        self.client = httpx.Client(
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
            timeout=httpx.Timeout(60, connect=10),
        )

    def stream(self, question: str, prompt: Prompt, index, query_terms) -> Iterator[str]:
        body = {"model": self.model, "temperature": 0, "stream": True, "max_tokens": 600,
                "messages": [{"role": "system", "content": prompt.system}] + prompt.messages}
        with self.client.stream("POST", "/chat/completions", json=body) as r:
            r.raise_for_status()
            for ev in _sse_lines(r):
                delta = ev["choices"][0]["delta"].get("content") if ev.get("choices") else None
                if delta:
                    yield delta


def make_generator(provider: str, model: str):
    if provider == "anthropic":
        return AnthropicGenerator(model)
    if provider == "openai":
        return OpenAIGenerator(model)
    return ExtractiveGenerator()


def verify_citations(text: str, n_sources: int) -> tuple[str, list[int]]:
    """Drop citation markers that point at sources that don't exist; return the cited source numbers."""
    cited: list[int] = []

    def fix(m: re.Match) -> str:
        n = int(m.group(1))
        if 1 <= n <= n_sources:
            if n not in cited:
                cited.append(n)
            return m.group(0)
        return ""

    return CITE.sub(fix, text), cited
