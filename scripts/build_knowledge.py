"""Chunk and embed everything in knowledge/documents, and save the result in knowledge/chunks to commit.

    python scripts/build_knowledge.py           build new and changed documents, remove chunks of deleted ones
    python scripts/build_knowledge.py --check   change nothing; fail if something needs building

Uses the embedding model in .env. Without one, the chunks are saved without vectors (the built-in vectors are free to
make, so the app makes them when it starts searching). Documents that did not change cost nothing.
"""
import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if VENV.exists() and Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
    import subprocess
    sys.exit(subprocess.run([str(VENV), __file__, *sys.argv[1:]]).returncode)
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import start  # noqa: E402

os.environ.update({k: v for k, v in start.read_env_file().items() if v})

from app import knowledge  # noqa: E402
from app.config import settings  # noqa: E402


def build(path: Path) -> dict:
    """Free keys allow few embeddings a minute, so wait and try again when the provider says to slow down."""
    for _ in range(3):
        try:
            return knowledge.build(path)
        except RuntimeError as e:
            if "(429)" not in str(e):
                raise
            print(f"  waiting a minute: the provider's rate limit was reached at {path.name}", flush=True)
            time.sleep(62)
    return knowledge.build(path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the knowledge base chunks and vectors.")
    ap.add_argument("--check", action="store_true", help="only report what needs building")
    check = ap.parse_args().check
    hosted = settings.embeddings == "openai"
    docs, problems = knowledge.documents(), 0
    folder = Path(settings.knowledge_dir)
    print(f"Vectors: {settings.openai_embed_model if hosted else 'none saved (no hosted embedding model in .env)'}")

    for p in sorted((folder / "documents").glob("*")):
        if p not in docs and p.name != ".gitkeep":
            problems += 1
            print(f"  SKIPPED  {p.name}: only PDF, TXT and MD files directly in this folder are read")
    for p in docs:
        old = knowledge.saved(p)
        ready = old is not None and (not hosted or all(settings.openai_embed_model in c.get("vectors", {}) for c in old["chunks"]))
        if check:
            problems += not ready
            print(f"  {'ok      ' if ready else 'TO BUILD'} {p.name}")
            continue
        try:
            n = len((old if ready else build(p))["chunks"])
        except Exception as e:
            problems += 1
            print(f"  FAILED   {p.name}: {type(e).__name__}: {str(e)[:300]}")
            continue
        if n == 0:
            problems += 1
            print(f"  EMPTY    {p.name}: no text found. A scanned PDF needs OCR first")
        else:
            print(f"  {'same    ' if ready else 'built   '} {p.name}: {n} chunks")

    names = {knowledge.chunk_file(p.name).name for p in docs}
    for f in sorted((folder / "chunks").glob("*.json")):
        if f.name not in names:
            problems += check
            print(f"  {'TO REMOVE' if check else 'removed '} {f.name}: its document is gone")
            if not check:
                f.unlink()
    if not docs:
        print(f"No documents yet. Put PDF, TXT or MD files in {folder / 'documents'} and run this again.")
    elif not check and not problems:
        print("Done. Commit the knowledge folder.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
