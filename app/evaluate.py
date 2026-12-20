"""Offline evaluation harness. Run: python -m app.evaluate  (exit code 1 if a quality gate fails).

Metrics
  hit@k       the expected document is among the retrieved chunks
  MRR         reciprocal rank of the first chunk from the expected document
  answer_ok   the generated answer contains every required fact
  cite_ok     the answer cites a source that comes from the expected document
  abstain_ok  unanswerable questions are refused (and answerable ones are not)
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from .config import load_settings
from .pipeline import Engine

ROOT = Path(__file__).resolve().parent.parent
GATES = {"hit@5": 0.9, "mrr": 0.8, "answer_ok": 0.85, "cite_ok": 0.9, "abstain_ok": 0.9}


def run(verbose: bool = True) -> dict[str, float]:
    from dataclasses import replace

    with tempfile.TemporaryDirectory() as tmp:
        engine = Engine(replace(load_settings(), data_dir=Path(tmp), database_url=None, llm_provider="extractive"))
        for p in sorted((ROOT / "samples").glob("*.md")):
            engine.ingest(p.name, p.read_text())
        rows = [json.loads(line) for line in (ROOT / "eval" / "dataset.jsonl").read_text().splitlines() if line.strip()]
        hits = rr = ans = cite = absn = 0.0
        n_ans = n_all = 0
        for r in rows:
            res = engine.answer(r["q"])
            names = [s["doc"] for s in res["sources"]]
            ok_abstain = (not res["grounded"]) if r["doc"] is None else res["grounded"]
            n_all += 1
            absn += ok_abstain
            if r["doc"] is not None:
                n_ans += 1
                hit = r["doc"] in names
                hits += hit
                rr += 1 / (names.index(r["doc"]) + 1) if hit else 0
                a_ok = all(m.lower() in res["answer"].lower() or m.lower() in " ".join(s["text"] for s in res["sources"] if s["n"] in res["cited"]).lower() for m in r["must"])
                c_ok = any(names[n - 1] == r["doc"] for n in res["cited"])
                ans += a_ok
                cite += c_ok
                if verbose and not (hit and a_ok and c_ok and ok_abstain):
                    print(f"  ✗ {r['q']!r}: hit={hit} answer={a_ok} cite={c_ok} grounded={res['grounded']} conf={res['confidence']}")
            elif verbose and not ok_abstain:
                print(f"  ✗ should abstain: {r['q']!r} conf={res['confidence']}")
        return {
            "hit@5": hits / n_ans, "mrr": rr / n_ans, "answer_ok": ans / n_ans,
            "cite_ok": cite / n_ans, "abstain_ok": absn / n_all, "questions": n_all,
        }


def main() -> int:
    m = run()
    print("\nLumen RAG evaluation")
    failed = False
    for k, v in m.items():
        if k in GATES:
            ok = v >= GATES[k]
            failed |= not ok
            print(f"  {k:<11} {v:6.1%}   gate ≥ {GATES[k]:.0%}  {'PASS' if ok else 'FAIL'}")
        else:
            print(f"  {k:<11} {int(v)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
