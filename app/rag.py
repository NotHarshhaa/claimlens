"""Retrieval over case documents, policy wording and historical claims, always with a citation.

Pipeline: chunk -> embed -> ChromaDB -> hybrid search (vector + BM25, fused by reciprocal rank) -> rerank.
Embeddings are a local hashing model (no download, no key, deterministic), so the whole pipeline runs offline
and in tests. Swap `embed()` for a hosted embedding model without touching the rest.
Retrieval only finds text. It never decides anything: every hit names the file, page or clause it came from.
"""
import hashlib
import json
import logging
import math
import re
from pathlib import Path

import chromadb
from rank_bm25 import BM25Okapi

from .config import settings

log = logging.getLogger("claimlens.rag")
DIM = 384
_STOP = set("the a an and or of to in on at is was were be been for with by as it its this that from are not no".split())
_client = None


# ---------- embeddings ----------

def _tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP]


def embed(texts: list[str]) -> list[list[float]]:
    """Hashing embedding over unigrams and bigrams: similar wording gives a similar vector."""
    out = []
    for text in texts:
        vec = [0.0] * DIM
        toks = _tokens(text)
        for gram in toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]:
            h = int(hashlib.md5(gram.encode()).hexdigest(), 16)
            vec[h % DIM] += 1.0 if h >> 64 & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        out.append([v / norm for v in vec])
    return out


# ---------- chunking ----------

_CLAUSE = re.compile(r"^(?:Section\s+)?(\d+(?:\.\d+)*)\.?\s+\S")


def chunk(text: str, max_chars: int = 600) -> list[dict]:
    """Split on policy clauses first, then paragraphs; carry the page marker and clause number as locator."""
    chunks, page, buf, clause = [], 1, [], None

    def flush():
        body = " ".join(buf).strip()
        if body:
            chunks.append({"text": body, "locator": {"page": page, **({"clause": clause} if clause else {})}})
        buf.clear()

    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"^\[page (\d+)\]$", line)
        if m:
            flush()
            page = int(m.group(1))
            continue
        if not line:
            flush()
            continue
        c = _CLAUSE.match(line)
        if c and "." in c.group(1):
            flush()
            clause = c.group(1)
        elif c:
            flush()
            clause = None
        if sum(len(b) for b in buf) + len(line) > max_chars:
            flush()
        buf.append(line)
    flush()
    return chunks


# ---------- index ----------

def client():
    global _client
    if _client is None:
        root = Path(settings.files_dir) / "chroma"
        root.mkdir(parents=True, exist_ok=True)
        _client = chromadb.PersistentClient(path=str(root))
    return _client


def _col(name: str):
    return client().get_or_create_collection(name, metadata={"hnsw:space": "cosine"})


def index_evidence(case_id: str, evidence_id: str, kind: str, filename: str, text: str) -> int:
    """Index one file's text. Re-running replaces the old chunks, so it is safe to repeat."""
    col = _col("evidence")
    col.delete(where={"evidence_id": evidence_id})
    parts = chunk(text)
    if not parts:
        return 0
    col.add(ids=[f"{evidence_id}:{i}" for i in range(len(parts))], documents=[p["text"] for p in parts],
            embeddings=embed([p["text"] for p in parts]),
            metadatas=[{"case_id": case_id, "evidence_id": evidence_id, "kind": kind, "filename": filename,
                        "locator": json.dumps(p["locator"])} for p in parts])
    return len(parts)


def index_history(path: Path | None = None) -> int:
    """Index the synthetic past-claims file. Idempotent: ids are fixed."""
    path = path or Path(__file__).with_name("history.json")
    claims = json.loads(path.read_text())
    col = _col("history")
    docs = [f"{c['title']}. {c['summary']} Outcome: {c['outcome']}" for c in claims]
    col.upsert(ids=[c["id"] for c in claims], documents=docs, embeddings=embed(docs),
               metadatas=[{"claim_id": c["id"], "title": c["title"], "outcome": c["outcome"],
                           "claim_type": c["claim_type"], "year": c["year"]} for c in claims])
    return len(claims)


# ---------- search ----------

def _rank(order: list[str]) -> dict[str, int]:
    return {i: r for r, i in enumerate(order)}


def _hybrid(col, query: str, where: dict, k: int) -> list[dict]:
    """Vector search and BM25 over the same filtered chunks, fused by reciprocal rank, then reranked."""
    got = col.get(where=where, include=["documents", "metadatas"])
    if not got["ids"]:
        return []
    ids, docs, metas = got["ids"], got["documents"], got["metadatas"]
    vec = col.query(query_embeddings=embed([query]), n_results=min(len(ids), max(k * 3, 10)), where=where)
    v_rank = _rank(vec["ids"][0])
    bm = BM25Okapi([_tokens(d) or ["_"] for d in docs])
    scores = bm.get_scores(_tokens(query) or ["_"])
    b_rank = _rank([ids[i] for i in sorted(range(len(ids)), key=lambda i: -scores[i]) if scores[i] > 0])
    q_terms = set(_tokens(query))
    hits = []
    for i, cid in enumerate(ids):
        if cid not in v_rank and cid not in b_rank:
            continue
        rrf = sum(1 / (60 + r[cid]) for r in (v_rank, b_rank) if cid in r)
        covered = len(q_terms & set(_tokens(docs[i]))) / (len(q_terms) or 1)
        hits.append({"id": cid, "text": docs[i], "meta": metas[i], "score": rrf * 30 + 0.5 * covered,
                     "matched_vector": cid in v_rank, "matched_keyword": cid in b_rank})
    hits.sort(key=lambda h: -h["score"])  # rerank: fused rank plus how many query terms the chunk covers
    return hits[:k]


def search_case(case_id: str, query: str, active_ids: set[str] | None = None, kinds: list[str] | None = None,
                k: int = 5) -> list[dict]:
    where: dict = {"case_id": case_id}
    if kinds:
        where = {"$and": [{"case_id": case_id}, {"kind": {"$in": kinds}}]}
    out = []
    for h in _hybrid(_col("evidence"), query, where, k * 2):
        m = h["meta"]
        if active_ids is not None and m["evidence_id"] not in active_ids:
            continue  # superseded or duplicate files are not cited as current
        out.append({"source": "case", "evidence_id": m["evidence_id"], "filename": m["filename"], "kind": m["kind"],
                    "locator": json.loads(m["locator"]), "text": h["text"], "score": round(h["score"], 3),
                    "matched": [n for n, f in (("meaning", h["matched_vector"]), ("keywords", h["matched_keyword"])) if f]})
    return out[:k]


def search_history(query: str, k: int = 3) -> list[dict]:
    index_history()
    col = _col("history")
    got = _hybrid(col, query, {"claim_type": "motor_collision"}, k)
    return [{"source": "history", "claim_id": h["meta"]["claim_id"], "title": h["meta"]["title"],
             "outcome": h["meta"]["outcome"], "year": h["meta"]["year"], "text": h["text"],
             "score": round(h["score"], 3)} for h in got]
