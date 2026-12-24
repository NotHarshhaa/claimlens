"""Run ClaimLens as a public demo:   python scripts/public_demo.py

Everything visitors do goes into a new temporary folder, which is deleted when the demo starts afresh: every DEMO_RESET_HOURS
(24 unless set), and whenever this program is restarted. It never touches the database or files of a normal run.
"""
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def environment(folder: Path) -> dict:
    env = {**os.environ, "PUBLIC_DEMO": "1", "APP_ENV": "production", "EMAIL_MODE": "off", "RATE_LIMIT": "1", "MASK_PERSONAL_DATA": "1",
           "DATABASE_URL": f"sqlite:///{(folder / 'demo.db').as_posix()}", "FILES_DIR": str(folder / "files"), "INLINE_WORKER": "1",
           "JWT_SECRET": secrets.token_hex(32),  # new each time, so old sign-ins end together with the data
           "ANONYMIZED_TELEMETRY": "False"}
    env.setdefault("AI_DAILY_CALLS", "300")
    if env.get("AI_MODE") == "openai" and not env.get("OPENAI_API_KEY") or env.get("AI_MODE") == "claude" and not env.get("ANTHROPIC_API_KEY"):
        print("No API key is set, so the demo runs without live AI: the rules still work and the chat is off.", flush=True)
        env["AI_MODE"] = "mock"
    return env


def delete(folder: Path) -> None:
    for _ in range(20):  # Windows lets go of the files of a stopped program only after a moment
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.5)
    print(f"Could not delete the old demo data in {folder}", flush=True)


def main() -> int:
    hours = float(os.getenv("DEMO_RESET_HOURS") or 24)
    stopping = False
    app = None

    def stop(*_):
        nonlocal stopping
        stopping = True
        if app:
            app.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopping:
        folder = Path(tempfile.mkdtemp(prefix="claimlens-public-"))
        try:
            app = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", os.getenv("HOST", "0.0.0.0"),
                                    "--port", os.getenv("PORT", "7860"), "--no-access-log"], cwd=ROOT, env=environment(folder))
            try:
                code = app.wait(timeout=hours * 3600)
            except subprocess.TimeoutExpired:
                print("Starting afresh", flush=True)
                app.terminate()
                try:
                    app.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    app.kill()
                    app.wait()
                continue
            return 0 if stopping else code or 1  # it ended by itself: let the host see that, instead of trying forever
        finally:
            delete(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
