import os
from dataclasses import replace

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="needs Postgres with pgvector (TEST_DATABASE_URL)")


def test_pgvector_end_to_end(tmp_path):
    from fastapi.testclient import TestClient

    from app.config import load_settings
    from app.main import create_app

    s = replace(load_settings(), data_dir=tmp_path, database_url=os.environ["TEST_DATABASE_URL"], llm_provider="extractive", rate_limit_per_min=10_000)
    c = TestClient(create_app(s))
    c.post("/api/samples")
    r = c.post("/api/chat", json={"question": "What is the home office stipend?"}).json()
    assert r["grounded"] and "600" in r["answer"]
    assert c.get("/api/status").json()["store"] == "PgVectorStore"
