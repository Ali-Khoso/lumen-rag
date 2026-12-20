"""Text utilities: tokenising, light stemming, sentence splitting, token budgeting, PII redaction."""
from __future__ import annotations

import math
import re

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_PIECE = re.compile(r"\w+|[^\w\s]", re.UNICODE)
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(\[])|\n{2,}|\n(?=[-*•]\s)")

STOPWORDS = frozenset(
    """a about above after again all also am an and any are as at be because been before being below between both but by
    can could did do does doing down during each few for from further had has have having he her here hers him his how i
    if in into is it its me more most my no nor not of off on once only or other our out over own same she should so some
    such than that the their them then there these they this those through to too under until up us very was we were what
    get got many much long need make use give take go does whats
    when where which while who whom why will with would you your yours tell please""".split()
)

_DERIV = ("ingly", "edly", "ations", "ation", "ments", "ment", "ness", "ing", "ed", "ly")


def stem(word: str) -> str:
    """Two-pass light stemmer: plurals first, then one derivational suffix, so 'meetings' == 'meeting' == 'meet'."""
    if len(word) <= 3 or word.isdigit():
        return word
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("sses"):
        word = word[:-2]
    elif word.endswith("es") and len(word) > 4 and word[-3] in "xzsh":
        word = word[:-2]
    elif word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3:
        word = word[:-1]
    for suf in _DERIV:
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            return word[: -len(suf)]
    return word


def terms(text: str) -> list[str]:
    """Lower-cased, stop-word-free, stemmed terms."""
    out = []
    for w in _WORD.findall(text.lower()):
        w = w.replace("'s", "")
        if w in STOPWORDS or len(w) < 2:
            continue
        out.append(stem(w))
    return out


def sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENT.split(text) if p and p.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def count_tokens(text: str) -> int:
    """Cheap model-agnostic estimate (~ BPE): words, punctuation, and extra for long words."""
    n = 0
    for piece in _PIECE.findall(text):
        n += 1 + (len(piece) - 1) // 7 if piece[0].isalnum() else 1
    return n


def truncate_tokens(text: str, budget: int) -> str:
    if count_tokens(text) <= budget:
        return text
    words, out, used = text.split(), [], 0
    for w in words:
        c = count_tokens(w)
        if used + c > budget:
            break
        out.append(w)
        used += c
    return " ".join(out).rstrip(",;:") + "…"


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{7,}\d")
_KEY = re.compile(r"\b(?:sk|pk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{12,}\b")


def redact(text: str) -> str:
    """Remove emails, phone numbers and API-key-looking strings before logging."""
    text = _EMAIL.sub("[email]", text)
    text = _KEY.sub("[secret]", text)
    return _PHONE.sub("[phone]", text)


def idf(df: int, n: int) -> float:
    return math.log(1 + (n - df + 0.5) / (df + 0.5))
