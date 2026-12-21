import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def _env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("claimlens")
    os.environ.update(DATABASE_URL=os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp}/test.db", FILES_DIR=str(tmp / "files"),
                      AI_MODE="mock", INLINE_WORKER="0", RETRY_BACKOFF_S="0", MAX_ACTION_ATTEMPTS="3")
    subprocess.run([sys.executable, str(ROOT / "scripts/make_sample.py"), str(tmp / "sample")], check=True,
                   capture_output=True)
    os.environ["SAMPLE_DIR"] = str(tmp / "sample")
    yield


@pytest.fixture(scope="session")
def client(_env):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def sample():
    return Path(os.environ["SAMPLE_DIR"])


def auth(client, user):
    return {"Authorization": "Bearer " + client.post("/auth/token", json={"user_id": user}).json()["access_token"]}
