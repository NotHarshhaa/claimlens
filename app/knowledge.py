"""The shared knowledge base: general documents kept in the repository, searched for every claim.

    knowledge/documents/   the source files (PDF with a text layer, TXT, MD)
    knowledge/chunks/      one JSON per document, written by scripts/build_knowledge.py: each chunk with its page and
                           clause, and its vector per hosted embedding model

ChromaDB is rebuilt from these files on each computer, so a fresh clone needs no embedding calls for them. A document
that is new or changed since the last build is still used: it is chunked and embedded when the app first searches.
Claim files never belong here: they are uploaded to their own case, so one claim's facts cannot reach another.
"""
import hashlib
import json
import logging
import re
import threading
from pathlib import Path

from . import rag
from .config import settings
from .extractors import pdf_pages

log = logging.getLogger("claimlens.knowledge")
SUFFIXES = {".pdf", ".txt", ".md"}
MAX_CHARS = 600
# Bump when read_text() or rag.chunk() changes what comes out, so that saved chunks are not reused.
CHUNKER = "1"
_lock = threading.Lock()
_synced = None


def documents() -> list[Path]:
    folder = Path(settings.knowledge_dir) / "documents"
    return sorted(p for p in folder.glob("*") if p.is_file() and p.suffix.lower() in SUFFIXES) if folder.exists() else []


def chunk_file(name: str) -> Path:
    return Path(settings.knowledge_dir) / "chunks" / f"{name}.json"


def fingerprint(path: Path) -> str:
    return hashlib.sha256(CHUNKER.encode() + path.read_bytes()).hexdigest()


def read_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        text = "\n\n".join(f"[page {n}]\n{t}" for n, t in enumerate(pdf_pages(str(path)), 1))
    else:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        if path.suffix.lower() == ".md":  # quoted lines are notes to the reader, such as "synthetic document": not knowledge
            text = re.sub(r"(?m)^>.*\n?", "", text)
    text = re.sub(r"(?m)^(#+ .*)\n\s*\n", r"\1\n", text)  # a Markdown heading stays with the text below it
    lines: list[str] = []
    for line in text.splitlines():  # rag.chunk() splits between lines, so a paragraph on one line is cut at its sentences
        lines += re.split(r"(?<=[.!?])\s+", line) if len(line) > MAX_CHARS else [line]
    return "\n".join(lines)


def make_chunks(path: Path) -> list[dict]:
    chunks = rag.chunk(read_text(path), MAX_CHARS)
    if path.suffix.lower() != ".pdf":
        for c in chunks:
            c["locator"].pop("page", None)  # a text file has no pages
    return chunks


def saved(path: Path) -> dict | None:
    """The committed chunks of a document, or None if they are missing, damaged or from another version of it."""
    try:
        data = json.loads(chunk_file(path.name).read_text(encoding="utf-8"))
        return data if data["fingerprint"] == fingerprint(path) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _vectors(chunks: list[dict]) -> list[list[float]]:
    if settings.embeddings == "openai":
        packed = [c.get("vectors", {}).get(settings.openai_embed_model) for c in chunks]
        fresh = iter(rag.embed([c["text"] for c, v in zip(chunks, packed) if not v]) if not all(packed) else [])
        return [rag.unpack(v) if v else next(fresh) for v in packed]
    return rag.embed([c["text"] for c in chunks])


def build(path: Path) -> dict:
    """Chunk one document and save it with its vectors. Vectors saved earlier for other models are kept."""
    old = saved(path)
    chunks = old["chunks"] if old else make_chunks(path)
    if not old:  # the document changed: passages that stayed the same keep their vectors
        try:
            before = {c["text"]: c["vectors"] for c in json.loads(chunk_file(path.name).read_text(encoding="utf-8"))["chunks"] if c.get("vectors")}
        except (OSError, ValueError, KeyError, TypeError):
            before = {}
        for c in chunks:
            if c["text"] in before:
                c["vectors"] = before[c["text"]]
    if chunks and settings.embeddings == "openai":
        for c, v in zip(chunks, _vectors(chunks)):
            c.setdefault("vectors", {})[settings.openai_embed_model] = rag.pack(v)
    data = {"document": path.name, "fingerprint": fingerprint(path), "chunks": chunks}
    out = chunk_file(path.name)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return data


def sync() -> None:
    """Make ChromaDB match the knowledge folder. Cheap when nothing changed, so every search may call it."""
    global _synced
    docs = documents()
    state = (settings.files_dir, settings.embeddings, settings.openai_embed_model, settings.knowledge_dir,
             tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in docs))
    with _lock:
        if state == _synced:
            return
        col = rag._col("knowledge")
        have: dict[str, set[str]] = {}
        for m in col.get(include=["metadatas"])["metadatas"]:
            have.setdefault(m["filename"], set()).add(m["version"])
        for name in have.keys() - {p.name for p in docs}:
            col.delete(where={"filename": name})
        failed = False
        for p in docs:
            version = f"{fingerprint(p)}:{settings.openai_embed_model if settings.embeddings == 'openai' else 'local'}"
            if have.get(p.name) == {version}:
                continue
            try:
                chunks = (saved(p) or {}).get("chunks") or make_chunks(p)
                vectors = _vectors(chunks) if chunks else []
                col.delete(where={"filename": p.name})
                if chunks:
                    col.add(ids=[f"{p.name}:{i}" for i in range(len(chunks))], documents=[c["text"] for c in chunks],
                            embeddings=vectors,
                            metadatas=[{"filename": p.name, "version": version, "locator": json.dumps(c["locator"]),
                                        "vector": rag.pack(v)} for c, v in zip(chunks, vectors)])
            except Exception:  # one bad document must not take the others, or the chat, down with it
                failed = True
                log.exception("knowledge document %s could not be indexed", p.name)
        _synced = None if failed else state


def search(query: str, k: int = 4, home: bool = True) -> list[dict]:
    """The best passages. With home=False (a motor claim), documents named property-* are left out."""
    if not documents():
        return []
    sync()
    return [{"source": "knowledge", "filename": h["meta"]["filename"], "locator": json.loads(h["meta"]["locator"]),
             "text": h["text"], "score": round(h["score"], 3),
             "matched": [n for n, f in (("meaning", h["matched_vector"]), ("keywords", h["matched_keyword"])) if f]}
            for h in rag._hybrid(rag._col("knowledge"), query, None, k if home else k * 3)
            if home or not h["meta"]["filename"].startswith("property-")][:k]
