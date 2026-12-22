from dataclasses import replace

from fastapi.testclient import TestClient

from app.feedback import FeedbackLog
from app.main import create_app
from app.metrics import Histogram, Metrics


def test_histogram_is_cumulative():
    h = Histogram()
    for v in (0.005, 0.2, 3.0):
        h.observe(v)
    out = "\n".join(h.lines("x", "help"))
    assert 'x_bucket{le="0.01"} 1' in out and 'x_bucket{le="0.25"} 2' in out and 'x_bucket{le="+Inf"} 3' in out and "x_count 3" in out


def test_metrics_endpoint_reflects_traffic(client):
    client.post("/api/chat", json={"question": "What is the home office stipend?"})
    client.post("/api/chat", json={"question": "What is the capital of Australia?"})
    text = client.get("/metrics").text
    assert 'lumen_questions_total{outcome="grounded"} 1' in text and 'lumen_questions_total{outcome="abstained"} 1' in text
    assert "lumen_answer_seconds_count 2" in text and "lumen_documents_ingested_total 5" in text
    snap = client.get("/api/status").json()["metrics"]
    assert snap["questions"] == 2 and snap["abstained"] == 1


def test_cost_is_estimated_only_for_model_calls():
    m = Metrics(price_in_per_mtok=3.0, price_out_per_mtok=15.0)
    toks = {"system": 100, "history": 0, "context": 900, "question": 10, "answer": 100}
    m.record_question(grounded=True, degraded=False, model="extractive", tokens=toks, total_ms=10, retrieval_ms=5)
    assert m.cost_usd == 0
    m.record_question(grounded=True, degraded=False, model="anthropic:x", tokens=toks, total_ms=900, retrieval_ms=5)
    assert abs(m.cost_usd - (1010 * 3 + 100 * 15) / 1e6) < 1e-12


def test_feedback_roundtrip_and_privacy(client):
    body = {"rating": "down", "question": "Email me at ali@example.com about the stipend", "answer": "600 euros", "comment": "call +92 302 3415810", "grounded": True, "confidence": 0.9}
    assert client.post("/api/feedback", json=body).status_code == 201
    assert client.post("/api/feedback", json={**body, "rating": "up"}).status_code == 201
    s = client.get("/api/feedback/summary").json()
    assert s["up"] == 1 and s["down"] == 1 and s["satisfaction"] == 0.5
    stored = s["recent_downvotes"][0]
    assert "ali@example.com" not in stored["question"] and "3415810" not in stored["comment"]
    assert 'lumen_feedback_total{rating="down"} 1' in client.get("/metrics").text


def test_feedback_validation(client):
    assert client.post("/api/feedback", json={"rating": "meh", "question": "q", "answer": "a"}).status_code == 422


def test_feedback_is_per_owner(tmp_path):
    log = FeedbackLog(tmp_path / "f.db")
    log.add("a@x.io", "down", "q", "a", "", True, 0.5, "m")
    assert log.summary("a@x.io")["down"] == 1 and log.summary("b@x.io")["down"] == 0


def test_metrics_are_protected_when_api_key_is_set(settings):
    c = TestClient(create_app(replace(settings, api_key="k3y")))
    assert c.get("/metrics").status_code == 401
    assert c.get("/metrics", headers={"authorization": "Bearer k3y"}).status_code == 200
