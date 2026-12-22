from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.auth import hash_password, load_secret, make_token, read_token, valid_email, verify_password
from app.main import create_app

SECRET = b"k" * 32
DOC = "# Secrets\nThe vault passphrase for project Aurora is mango-lantern-42 and it rotates every quarter."


@pytest.fixture()
def acc(settings):
    return TestClient(create_app(replace(settings, auth_mode="accounts")))


def signup(c, email, pw="correct horse"):
    r = c.post("/api/auth/signup", json={"email": email, "password": pw})
    assert r.status_code == 201, r.text
    return {"authorization": f"Bearer {r.json()['token']}"}


def test_password_hash_and_token_roundtrip():
    h = hash_password("hunter2hunter2", iterations=1000)
    assert verify_password("hunter2hunter2", h) and not verify_password("wrong-pass", h) and not verify_password("x", "garbage")
    t = make_token("a@b.co", SECRET, ttl=60, now=1000)
    assert read_token(t, SECRET, now=1030) == "a@b.co"
    assert read_token(t, SECRET, now=1100) is None            # expired
    assert read_token(t, b"other" * 8, now=1030) is None       # wrong key
    assert read_token(t[:-2] + "xx", SECRET, now=1030) is None  # tampered
    assert read_token("nonsense", SECRET) is None


def test_email_validation():
    assert valid_email("ali@example.com") and not valid_email("not-an-email") and not valid_email("a@b")


def test_secret_is_persisted(tmp_path):
    assert load_secret(tmp_path) == load_secret(tmp_path) and (tmp_path / "secret.key").stat().st_mode & 0o077 == 0


def test_signup_login_flow(acc):
    assert acc.get("/api/config").json() == {"auth": "accounts"}
    assert acc.get("/api/documents").status_code == 401
    signup(acc, "Ali@Example.com")
    assert acc.post("/api/auth/signup", json={"email": "ali@example.com", "password": "another pass"}).status_code == 409
    assert acc.post("/api/auth/signup", json={"email": "nope", "password": "longenough"}).status_code == 422
    assert acc.post("/api/auth/signup", json={"email": "x@y.io", "password": "short"}).status_code == 422
    ok = acc.post("/api/auth/login", json={"email": "ALI@example.com", "password": "correct horse"})
    assert ok.status_code == 200
    me = acc.get("/api/auth/me", headers={"authorization": f"Bearer {ok.json()['token']}"}).json()
    assert me == {"email": "ali@example.com"}
    bad = acc.post("/api/auth/login", json={"email": "ali@example.com", "password": "wrong password"})
    unknown = acc.post("/api/auth/login", json={"email": "ghost@example.com", "password": "wrong password"})
    assert bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()


def test_libraries_are_private(acc):
    a, b = signup(acc, "a@example.com"), signup(acc, "b@example.com")
    assert acc.post("/api/documents/text", json={"name": "aurora.md", "text": DOC}, headers=a).status_code == 201
    q = {"question": "What is the vault passphrase for project Aurora?"}
    assert "mango-lantern-42" in acc.post("/api/chat", json=q, headers=a).json()["answer"]
    rb = acc.post("/api/chat", json=q, headers=b).json()
    assert not rb["grounded"] and rb["sources"] == [] and "mango" not in rb["answer"]
    assert acc.get("/api/documents", headers=b).json()["documents"] == []
    doc_id = acc.get("/api/documents", headers=a).json()["documents"][0]["id"]
    assert acc.get(f"/api/documents/{doc_id}", headers=b).status_code == 404
    assert acc.delete(f"/api/documents/{doc_id}", headers=b).status_code == 404
    assert len(acc.get("/api/documents", headers=a).json()["documents"]) == 1


def test_same_file_can_live_in_two_libraries(acc):
    a, b = signup(acc, "a@example.com"), signup(acc, "b@example.com")
    for h in (a, b):
        r = acc.post("/api/documents/text", json={"name": "aurora.md", "text": DOC}, headers=h)
        assert r.status_code == 201 and r.json()["created_new"]
    assert not acc.post("/api/documents/text", json={"name": "aurora.md", "text": DOC}, headers=a).json()["created_new"]


def test_streaming_is_scoped_too(acc):
    a, b = signup(acc, "a@example.com"), signup(acc, "b@example.com")
    acc.post("/api/documents/text", json={"name": "aurora.md", "text": DOC}, headers=a)
    body = {"question": "What is the vault passphrase for project Aurora?"}
    assert "mango-lantern-42" in acc.post("/api/chat/stream", json=body, headers=a).text
    assert "mango-lantern-42" not in acc.post("/api/chat/stream", json=body, headers=b).text
