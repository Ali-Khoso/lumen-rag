"""Evidence highlighting: for every cited source, find the sentence the answer actually relied on.

Works for any generator, including paraphrasing LLMs: each claim (the words before a [n] marker) is matched to the
source sentence that shares the most of its content words."""
from __future__ import annotations

import re

from .text import sentences, terms

_MARK = re.compile(r"\[(\d+)\]")
MIN_OVERLAP = 0.34


def claims(answer: str) -> list[tuple[int, str]]:
    """Split the answer into (source number, claim text) pairs using the citation markers as boundaries."""
    out, pos = [], 0
    for m in _MARK.finditer(answer):
        seg = answer[pos : m.start()]
        seg = _MARK.sub(" ", seg).strip(" .;,:-\n")
        if len(terms(seg)) < 2 and out:  # "[1][2]" or "claim. [1]": reuse the previous claim text
            seg = out[-1][1]
        out.append((int(m.group(1)), seg))
        pos = m.end()
    return out


def find_evidence(answer: str, sources: list[dict]) -> dict[str, str]:
    """Return {source number: the sentence of that source which best supports the answer's claims about it}."""
    by_n = {s["n"]: s for s in sources}
    best: dict[int, tuple[float, str]] = {}
    for n, claim in claims(answer):
        src = by_n.get(n)
        ct = set(terms(claim))
        if not src or len(ct) < 2:
            continue
        for sent in sentences(src["text"]):
            st = set(terms(sent))
            shared = ct & st
            score = len(shared) / len(ct)
            if len(shared) >= 2 and score >= MIN_OVERLAP and score > best.get(n, (0, ""))[0]:
                best[n] = (score, sent)
    return {str(n): sent for n, (_, sent) in best.items()}
