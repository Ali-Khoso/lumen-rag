from app.rerank import FeatureReranker
from app.store import Chunk
from app.synonyms import expand, synonyms_of
from app.text import terms


def test_synonyms_expand_without_repeating_query_terms():
    q = terms("unused vacation days")
    extra = expand(q)
    assert "leav" in extra or "leave" in extra
    assert not set(extra) & set(q)
    assert synonyms_of("zzzz") == []


def test_synonym_aware_answer(client):
    r = client.post("/api/chat", json={"question": "Can unused vacation days carry over?"}).json()
    assert r["grounded"] and r["sources"][0]["doc"] == "04-leave-and-benefits.md" and "five" in r["answer"].lower()


def test_synonyms_do_not_make_unrelated_questions_answerable(client):
    assert not client.post("/api/chat", json={"question": "Who is the CEO of Northwind Studio?"}).json()["grounded"]


def test_feature_reranker_prefers_the_passage_that_answers():
    good = Chunk("a", "d", "Doc", 0, "Pricing", "The Business plan costs 15 euros per user per month.", 12)
    bad = Chunk("b", "d", "Doc", 1, "Support", "Business customers receive priority support and a plan for onboarding calls.", 12)
    q = "business plan cost"
    s = FeatureReranker().score(q, terms(q), [bad, good])
    assert s[1] > s[0]
    assert all(0 <= x <= 1 for x in s)
