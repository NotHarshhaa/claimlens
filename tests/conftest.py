import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Set before any test module imports `app`: settings and the database engine are read at import time.
# (`tests.conftest` is also imported by test modules, so reuse one folder per run.)
_TMP = Path(os.environ.get("CLAIMLENS_TEST_TMP") or tempfile.mkdtemp(prefix="claimlens-tests-"))
os.environ["CLAIMLENS_TEST_TMP"] = str(_TMP)
os.environ.update(DATABASE_URL=os.getenv("TEST_DATABASE_URL") or f"sqlite:///{_TMP}/test.db",
                  FILES_DIR=str(_TMP / "files"), AI_MODE="mock", INLINE_WORKER="0", RATE_LIMIT="0", AI_DAILY_CALLS="0", RETRY_BACKOFF_S="0",
                  MAX_ACTION_ATTEMPTS="3", SAMPLE_DIR=str(_TMP / "sample"),
                  KNOWLEDGE_DIR=str(_TMP / "knowledge"))


@pytest.fixture(scope="session", autouse=True)
def _env():
    subprocess.run([sys.executable, str(ROOT / "scripts/make_sample.py"), str(_TMP / "sample")], check=True,
                   capture_output=True)
    yield
    shutil.rmtree(_TMP, ignore_errors=True)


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
