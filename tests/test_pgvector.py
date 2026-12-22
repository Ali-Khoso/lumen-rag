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


def test_pgvector_libraries_are_private(tmp_path):
    from fastapi.testclient import TestClient

    from app.config import load_settings
    from app.main import create_app

    s = replace(load_settings(), data_dir=tmp_path, database_url=os.environ["TEST_DATABASE_URL"], llm_provider="extractive",
                rate_limit_per_min=10_000, auth_mode="accounts")
    c = TestClient(create_app(s))
    import uuid

    def new_user():
        r = c.post("/api/auth/signup", json={"email": f"{uuid.uuid4().hex[:8]}@example.com", "password": "correct horse"})
        return {"authorization": f"Bearer {r.json()['token']}"}

    a, b = new_user(), new_user()
    secret = f"The launch codeword is zebra-{uuid.uuid4().hex[:6]} and it is announced every spring."
    assert c.post("/api/documents/text", json={"name": "x.md", "text": "# Launch\n" + secret}, headers=a).status_code == 201
    q = {"question": "What is the launch codeword?"}
    assert c.post("/api/chat", json=q, headers=a).json()["grounded"]
    rb = c.post("/api/chat", json=q, headers=b).json()
    assert not rb["grounded"] and rb["sources"] == []
