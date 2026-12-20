"""Structure-aware chunking: split on headings, pack sentences to a token target, overlap neighbours."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .text import count_tokens, sentences

_HEADING = re.compile(r"^(#{1,4})\s+(.*\S)\s*$")


@dataclass
class RawChunk:
    ord: int
    heading: str
    text: str
    tokens: int


def _sections(text: str) -> list[tuple[str, str]]:
    """Return (heading path, body) pairs. Plain text becomes one section."""
    stack: list[tuple[int, str]] = []
    cur_lines: list[str] = []
    out: list[tuple[str, str]] = []

    def flush() -> None:
        body = "\n".join(cur_lines).strip()
        if body:
            out.append((" › ".join(h for _, h in stack), body))
        cur_lines.clear()

    for line in text.replace("\r\n", "\n").split("\n"):
        m = _HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, m.group(2)))
        else:
            cur_lines.append(line)
    flush()
    return out


def chunk_text(text: str, target: int = 180, overlap: int = 30) -> list[RawChunk]:
    if target <= overlap:
        raise ValueError("chunk target must exceed overlap")
    chunks: list[RawChunk] = []
    for heading, body in _sections(text):
        sents = sentences(body)
        window: list[str] = []
        used = 0
        for s in sents:
            c = count_tokens(s)
            if window and used + c > target:
                chunks.append(RawChunk(len(chunks), heading, " ".join(window), used))
                # carry the tail of the previous chunk forward as overlap
                tail: list[str] = []
                t = 0
                for prev in reversed(window):
                    pc = count_tokens(prev)
                    if t + pc > overlap:
                        break
                    tail.insert(0, prev)
                    t += pc
                window, used = tail, t
            window.append(s)
            used += c
        if window and (not chunks or " ".join(window) != chunks[-1].text):
            chunks.append(RawChunk(len(chunks), heading, " ".join(window), used))
    return chunks
