from app.benchmark import run


def test_full_pipeline_beats_baselines():
    results, n_q, n_unans, n_docs = run()
    by = {s.name: m for s, m in results}
    full = by["Lumen (full)"]
    assert n_q >= 40 and n_docs == 8
    assert full["mrr"] >= by["Hybrid (RRF)"]["mrr"] and full["mrr"] >= 0.9
    assert full["answers_when_it_should"] >= by["Hybrid (RRF)"]["answers_when_it_should"]
    assert full["answers_when_it_should"] >= 0.85 and full["refuses_when_it_should"] >= 0.85
