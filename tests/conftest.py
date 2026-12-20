from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app


@pytest.fixture()
def settings(tmp_path):
    return replace(load_settings(), data_dir=tmp_path, database_url=None, api_key=None,
                   llm_provider="extractive", rate_limit_per_min=10_000)


@pytest.fixture()
def client(settings):
    c = TestClient(create_app(settings))
    c.post("/api/samples")
    return c


SAMPLES = Path(__file__).resolve().parent.parent / "samples"
