"""Small domain-neutral synonym lexicon used for query expansion, so offline mode can match 'vacation' to 'leave'.
Swap in real semantic embeddings (EMBEDDINGS=openai or local) for broader coverage."""
from __future__ import annotations

from .text import terms

_GROUPS = """
vacation leave holiday pto
salary pay wage compensation
remote wfh telework
price cost fee pricing charge
laptop computer notebook
sick ill illness
manager boss supervisor
fire terminate dismiss
buy purchase
employee staff worker
phishing scam spoof
password passphrase credential
encrypt encryption cipher
support help assistance
delete remove erase
refund reimburse reimbursement
budget allowance stipend
quit resign
parental maternity paternity
insurance coverage
privacy confidentiality
bug defect
meeting call
premium priority
helpdesk support desk
""".strip().splitlines()

_GROUP_OF: dict[str, int] = {}
_MEMBERS: list[list[str]] = []
for line in _GROUPS:
    stems = list(dict.fromkeys(s for w in line.split() for s in terms(w)))
    for s in stems:
        _GROUP_OF.setdefault(s, len(_MEMBERS))
    _MEMBERS.append(stems)


def synonyms_of(term: str) -> list[str]:
    g = _GROUP_OF.get(term)
    return [s for s in _MEMBERS[g] if s != term] if g is not None else []


def expand(query_terms: list[str]) -> list[str]:
    """Extra terms (not already in the query) that mean the same as a query term."""
    have = set(query_terms)
    out: list[str] = []
    for t in query_terms:
        for s in synonyms_of(t):
            if s not in have and s not in out:
                out.append(s)
    return out
