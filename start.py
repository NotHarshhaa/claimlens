"""Start the whole ClaimLens demo with one command. No Docker, no database server.

    python start.py              start the demo (first run installs everything; later runs work offline)
    python start.py --prepare    install and build only, then stop: do this before the event, while online
    python start.py --security   run the live security check instead (scripts/security_check.py)
    python start.py --offline    make no AI calls: rules only, and the chat is off
    python start.py --streamlit  also start the Streamlit dashboard
    python start.py --keep       reopen the data from the last run instead of starting clean

With an AI provider set in .env, the demo uses it. It is tested first; if it fails, the demo starts in offline mode.

Needs only the standard library, so any Python 3.8+ can launch it. The app itself runs on Python 3.11 to 3.13 in .venv.
"""
import argparse
import hashlib
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
WEB, DIST = ROOT / "web", ROOT / "web" / "dist" / "index.html"
RUNS = ROOT / "data" / "demo"
SUPPORTED = ("3.13", "3.12", "3.11")


def fail(message):
    print("\nCannot start: " + message, file=sys.stderr)
    sys.exit(1)


def run(cmd, cwd=ROOT):
    try:
        subprocess.run([str(c) for c in cmd], cwd=str(cwd), check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        fail(f"this step failed: {' '.join(str(c) for c in cmd)}\n{e}")


def find_python():
    """A Python 3.11-3.13 already on this computer, as a command, or None."""
    options = [[sys.executable]] + [["py", "-" + v] for v in SUPPORTED] + [["python" + v] for v in SUPPORTED]
    for cmd in options:
        try:
            out = subprocess.run(cmd + ["-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                                 capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if out.returncode == 0 and out.stdout.strip() in SUPPORTED:
            return cmd
    return None


def ensure_python():
    want = hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()
    marker = VENV / "claimlens-requirements.sha256"
    if PY.exists() and marker.exists() and marker.read_text().strip() == want:
        return
    print("Installing Python packages. This happens once and takes a few minutes...", flush=True)
    uv = shutil.which("uv")
    if not PY.exists():
        python = find_python()
        if uv:
            run([uv, "venv", "--python", "3.13", VENV])
        elif python:
            run(python + ["-m", "venv", VENV])
        else:
            fail("ClaimLens needs Python 3.11, 3.12 or 3.13. Install 3.13 from https://www.python.org/downloads/ "
                 "and run this again.")
    if uv:
        run([uv, "pip", "install", "--python", PY, "-r", "requirements.txt"])
    else:
        run([PY, "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt"])
    marker.write_text(want)


def ensure_web():
    sources = [p for p in (WEB / "src").rglob("*") if p.is_file()]
    sources += [WEB / n for n in ("index.html", "package.json", "package-lock.json", "vite.config.ts")]
    newest = max(p.stat().st_mtime for p in sources if p.exists())
    if DIST.exists() and DIST.stat().st_mtime >= newest:
        return
    npm = shutil.which("npm")
    if npm is None:
        if DIST.exists():
            print("Note: npm is not installed, so the existing web build is used. It may be out of date.")
            return
        fail("the web UI is not built and npm is missing. Install Node.js 22 or later from https://nodejs.org, "
             "or copy web/dist from a computer where it is built.")
    print("Building the web UI...", flush=True)
    if not (WEB / "node_modules").exists():
        run([npm, "ci", "--no-audit", "--no-fund"], WEB)
    run([npm, "run", "build"], WEB)


def port_free(port):
    """Free means nobody answers on IPv4 or IPv6. (Docker Desktop can hold a port on only one of them.)"""
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                if s.connect_ex((host, port)) == 0:
                    return False
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def pick_port(first):
    for port in range(first, first + 50):
        if port_free(port):
            if port != first:
                print(f"Port {first} is in use by another program, so this uses {port}.")
            return port
    fail(f"no free port between {first} and {first + 49}")


def read_env_file():
    values = {}
    path = ROOT / ".env"
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        name, eq, value = line.strip().partition("=")
        if eq and not name.startswith("#"):
            values[name.strip()] = value.strip().strip("\"'")
    return values


AI_PROBE = """
import app
from app import ai, rag
from app.config import settings
text = "It was raining at 18:45."
if settings.ai_mode == "claude": ai._claude_extract(text)
elif settings.ai_mode == "openai": ai._openai_extract(text)
try:
    rag.embed([text])
except Exception as e:
    print("NO_EMBEDDINGS", " ".join(str(e).split())[:200])
"""


def explain(stderr):
    """The useful part of a provider error: Google and OpenAI put it in a JSON "message"."""
    found = re.search(r'"message":\s*"([^"]{1,300})', stderr)
    return found.group(1) if found else (stderr.strip().splitlines() or ["unknown error"])[-1][:300]


def ai_settings(env):
    """The provider settings from .env if one small test call works, else offline mode."""
    offline = {"AI_MODE": "mock", "EMBEDDINGS": "local"}
    live = {**offline, **read_env_file(), "AI_TIMEOUT_S": "25",
            "AI_CACHE_DIR": str(RUNS / "ai-cache")}  # rehearsing once saves quota and time on stage
    if live["AI_MODE"] not in ("claude", "openai"):
        print("No AI provider is set in .env, so this runs offline and the chat is off.")
        return offline
    print("Testing the AI provider...", flush=True)
    try:
        r = subprocess.run([str(PY), "-c", AI_PROBE], cwd=str(ROOT), env={**env, **live}, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=90)
        problem = None if r.returncode == 0 else explain(r.stderr)
    except subprocess.TimeoutExpired:
        problem = "it did not answer in time"
    if problem:
        print(f"\n  WARNING: the AI provider did not work: {problem}\n  Starting in offline mode. The chat is off.\n")
        return offline
    if "NO_EMBEDDINGS" in r.stdout:  # a gateway may offer chat models only: keep the live AI, search with the built-in vectors
        print(f"\n  Note: the embedding model did not work, so search uses the built-in one. The AI is still live."
              f"\n  {r.stdout.split('NO_EMBEDDINGS', 1)[1].strip()}\n")
        live["EMBEDDINGS"] = "local"
    return live


EMAIL_SETTINGS = ("EMAIL_MODE", "SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY", "SMTP_USER", "SMTP_PASSWORD", "EMAIL_FROM", "EMAIL_TEST_TO")
EMAIL_PROBE = """
import sys
from app import mailer
from app.config import settings
try:
    settings.validate_email()
    mailer.probe()
except Exception as e:
    sys.exit(str(e))
"""


def email_settings(env):
    """The mail server from .env if it lets us sign in, else simulated. Nothing is sent by the test."""
    off = {**dict.fromkeys(EMAIL_SETTINGS, ""), "EMAIL_MODE": "off"}
    found = {k: v for k, v in read_env_file().items() if k in EMAIL_SETTINGS}
    if found.get("EMAIL_MODE", "off").lower() in ("", "off"):
        return off
    print("Testing the mail server...", flush=True)
    live = {**off, **found}
    try:
        r = subprocess.run([str(PY), "-c", EMAIL_PROBE], cwd=str(ROOT), env={**env, **live}, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        problem = None if r.returncode == 0 else (r.stderr.strip().splitlines() or ["unknown error"])[-1][:300]
    except subprocess.TimeoutExpired:
        problem = "it did not answer in time"
    if problem:
        print(f"\n  WARNING: email did not work: {problem}\n  Starting with simulated email. Nothing will be sent.\n")
        return off
    return live


def run_folder(keep):
    old = sorted(p for p in RUNS.glob("*") if (p / "claimlens.db").exists()) if RUNS.exists() else []
    if keep and old:
        return old[-1]
    folder = RUNS / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def wait_for(url, proc, seconds=90):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # a company proxy must not see localhost
    end = time.time() + seconds
    while time.time() < end:
        if proc.poll() is not None:
            return False
        try:
            with opener.open(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(0.3)
    return False


def main():
    ap = argparse.ArgumentParser(description="Start the ClaimLens demo without Docker.")
    ap.add_argument("--prepare", action="store_true", help="install and build only")
    ap.add_argument("--security", action="store_true", help="run the live security check")
    ap.add_argument("--offline", action="store_true", help="make no AI calls (the chat is off)")
    ap.add_argument("--ai", action="store_true", help=argparse.SUPPRESS)  # now the default
    ap.add_argument("--streamlit", action="store_true", help="also start the Streamlit dashboard")
    ap.add_argument("--keep", action="store_true", help="reopen the last run's data")
    ap.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = ap.parse_args()

    ensure_python()
    if args.security:
        sys.exit(subprocess.run([str(PY), "scripts/security_check.py"], cwd=str(ROOT)).returncode)
    ensure_web()
    if args.prepare:
        print("\nReady. Start the demo with:  python start.py   (Windows: .\\start.cmd)")
        return

    folder = run_folder(args.keep)
    # Every value is set here, so settings left over in this terminal cannot change the demo.
    env = {**os.environ, "APP_ENV": "development", "ALLOW_DEMO_AUTH": "auto", "INLINE_WORKER": "auto",
           "DATABASE_URL": f"sqlite:///{(folder / 'claimlens.db').as_posix()}", "FILES_DIR": str(folder / "files"),
           "JWT_SECRET": secrets.token_hex(32), "AI_MODE": "mock", "EMBEDDINGS": "local",
           "ANONYMIZED_TELEMETRY": "False", "PYTHONUTF8": "1",
           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}  # local calls skip any proxy
    if not args.offline:
        env.update(ai_settings(env))
    env.update(email_settings(env))

    port = pick_port(8000)
    url = f"http://127.0.0.1:{port}"
    log_path = folder / "server.log"
    procs = []
    with open(log_path, "ab") as log:
        try:
            # 127.0.0.1 only: demo sign-in has no passwords, so nobody else on the venue Wi-Fi may reach it.
            api = subprocess.Popen([str(PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                    "--port", str(port)], cwd=str(ROOT), env=env, stdout=log, stderr=log)
            procs.append(api)
            print("Starting ClaimLens...", flush=True)
            if not wait_for(url + "/health", api):
                print(log_path.read_text(encoding="utf-8", errors="replace")[-2000:])
                fail(f"the server did not start. Full log: {log_path}")
            print(f"\n  ClaimLens is ready:  {url}")
            print(f"  AI mode:             {'offline' if env['AI_MODE'] == 'mock' else 'live, ' + env.get('OPENAI_MODEL' if env['AI_MODE'] == 'openai' else 'EXTRACT_MODEL', env['AI_MODE'])}")
            print("  Email:               " + ("simulated, nothing is sent" if env["EMAIL_MODE"] == "off" else
                                             f"test, all to {env['EMAIL_TEST_TO']}" if env["EMAIL_TEST_TO"] else f"LIVE, sent from {env['EMAIL_FROM']}"))
            if args.streamlit:
                st_port = pick_port(8501)
                procs.append(subprocess.Popen(
                    [str(PY), "-m", "streamlit", "run", "streamlit_app.py", "--server.address", "127.0.0.1",
                     "--server.port", str(st_port), "--server.headless", "true"],
                    cwd=str(ROOT), env={**env, "API_URL": url}, stdout=log, stderr=log))
                print(f"  Streamlit dashboard: http://127.0.0.1:{st_port}")
            print("\n  Keep this window open. Press Ctrl+C to stop.\n", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            while api.poll() is None:
                time.sleep(0.5)
            fail(f"the server stopped by itself. Full log: {log_path}")
        except KeyboardInterrupt:
            print("Stopping...")
        finally:
            for p in procs:
                if p.poll() is None:
                    p.terminate()
            for p in procs:
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()


if __name__ == "__main__":
    main()
