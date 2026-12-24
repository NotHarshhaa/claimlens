"""Retrieval over case documents, policy wording and historical claims, always with a citation.

Pipeline: chunk -> embed -> ChromaDB -> hybrid search (vector + BM25) -> rerank.
Embeddings are a local hashing model (no download, no key, deterministic), so the whole pipeline runs offline
and in tests. Swap `embed()` for a hosted embedding model without touching the rest.
Retrieval only finds text. It never decides anything: every hit names the file, page or clause it came from.
"""
import base64
import hashlib
import json
import logging
import math
import re
import struct
from pathlib import Path

import chromadb
import numpy as np
from rank_bm25 import BM25Okapi

from . import guardrails
from .config import settings

log = logging.getLogger("claimlens.rag")
DIM = 384
_STOP = set("the a an and or of to in on at is was were be been for with by as it its this that from are not no".split())
_client = None


# ---------- embeddings ----------

def _tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP]


def embed(texts: list[str]) -> list[list[float]]:
    """Vectors for texts: a hosted model when EMBEDDINGS=openai, else the local hashing model."""
    if settings.embeddings == "openai":
        return _openai_embed(texts)
    return _hash_embed(texts)


_vectors: dict[str, list[float]] = {}


def _openai_embed(texts: list[str]) -> list[list[float]]:
    """Hosted vectors, each text paid for once: kept in memory, and on disk when AI_CACHE_DIR is set."""
    mask = guardrails.Mask(stable=True)
    texts = [mask.hide(t) for t in texts]
    folder = Path(settings.ai_cache_dir) if settings.ai_cache_dir else None
    keys = [hashlib.sha256(f"{settings.openai_base_url}|{settings.openai_embed_model}|{t}".encode()).hexdigest() for t in texts]
    missing: dict[str, str] = {}
    for key, text in zip(keys, texts):
        if key in _vectors:
            continue
        try:
            _vectors[key] = json.loads((folder / f"{key}.json").read_text())
        except (OSError, ValueError, TypeError):  # not cached on disk, a damaged file, or no folder
            missing[key] = text
    if missing:
        for key, vec in zip(missing, _request_embeddings(list(missing.values()))):
            _vectors[key] = vec
            if folder:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{key}.json").write_text(json.dumps(vec))
    return [_vectors[k] for k in keys]


def _request_embeddings(texts: list[str]) -> list[list[float]]:
    from . import ai

    http, out = ai._openai_client(), []
    for i in range(0, len(texts), 64):
        r = ai._openai_post(http, "/embeddings", {"model": settings.openai_embed_model, "input": texts[i:i + 64]})
        if r.status_code >= 400:
            raise RuntimeError(f"embedding request failed ({r.status_code}): {r.text[:300]}")
        out += [d["embedding"] for _, d in sorted(enumerate(r.json()["data"]), key=lambda x: x[1].get("index", x[0]))]
    return out


def _hash_embed(texts: list[str]) -> list[list[float]]:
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


def pack(vector: list[float]) -> str:
    """A vector as base64 of 32-bit floats: about a quarter of the size of the numbers written out."""
    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode()


def unpack(text: str) -> list[float]:
    raw = base64.b64decode(text)
    return list(struct.unpack(f"<{len(raw) // 4}f", raw))


# ---------- chunking ----------

_CLAUSE = re.compile(r"^(?:Section\s+)?(\d+(?:\.\d+)*)\.?\s+\S")


def chunk(text: str, max_chars: int = 600) -> list[dict]:
    """Split on policy clauses first, then paragraphs; carry the page marker, clause number and section heading as locator."""
    chunks, page, buf, clause, section = [], 1, [], None, None

    def flush():
        body = " ".join(buf).strip()
        if body:
            chunks.append({"text": body, "locator": {"page": page, **({"clause": clause} if clause else {}),
                                                    **({"section": section} if clause and section else {})}})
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
            if line.startswith("Section"):
                section = line  # "What we do not cover" is what makes the clauses below it exclusions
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
    # One collection per embedding kind: vectors from different models cannot be compared (or even have the same length).
    return client().get_or_create_collection(f"{name}-{settings.embeddings}", metadata={"hnsw:space": "cosine"})


def index_evidence(case_id: str, evidence_id: str, kind: str, filename: str, text: str) -> int:
    """Index one file's text. Re-running replaces the old chunks, so it is safe to repeat."""
    col = _col("evidence")
    col.delete(where={"evidence_id": evidence_id})
    parts = chunk(text)
    if not parts:
        return 0
    vectors = embed([p["text"] for p in parts])
    col.add(ids=[f"{evidence_id}:{i}" for i in range(len(parts))], documents=[p["text"] for p in parts],
            embeddings=vectors,
            metadatas=[{"case_id": case_id, "evidence_id": evidence_id, "kind": kind, "filename": filename,
                        "locator": json.dumps(p["locator"]), "vector": pack(v)} for p, v in zip(parts, vectors)])
    return len(parts)


HOME_TYPES = ["property_fire", "property_flood", "property_theft", "property_structural"]


def index_history(path: Path | None = None) -> int:
    """Index the synthetic past-claims file. Idempotent: ids are fixed."""
    path = path or Path(__file__).with_name("history.json")
    claims = json.loads(path.read_text(encoding="utf-8"))
    col = _col("history")
    if col.count() >= len(claims):
        return len(claims)  # already indexed: do not pay for embeddings again
    docs = [f"{c['title']}. {c['summary']} Outcome: {c['outcome']}" for c in claims]
    col.upsert(ids=[c["id"] for c in claims], documents=docs, embeddings=(vectors := embed(docs)),
               metadatas=[{"claim_id": c["id"], "title": c["title"], "outcome": c["outcome"],
                           "claim_type": c["claim_type"], "year": c["year"], "vector": pack(v)} for c, v in zip(claims, vectors)])
    return len(claims)


# ---------- search ----------

def _rank(order: list[str]) -> dict[str, int]:
    return {i: r for r, i in enumerate(order)}


def _nearest(col, vector: list[float], where: dict | None, n: int, ids: list[str], metas: list[dict]) -> dict[str, float]:
    """The n nearest chunks, nearest first, with their cosine distance.

    ChromaDB sometimes cannot load the index of a small collection ("Nothing found on disk", seen with 1.5.9). Its text
    and metadata stay readable, so each chunk's metadata holds a copy of its vector and the distances are worked out here.
    """
    try:
        got = col.query(query_embeddings=[vector], n_results=n, where=where, include=["distances"])
        return dict(zip(got["ids"][0], got["distances"][0]))
    except chromadb.errors.InternalError as e:
        if not all(m.get("vector") for m in metas):
            raise
        log.warning("ChromaDB index for %s failed, using the stored vectors: %s", col.name, e)
    stored, q = np.array([unpack(m["vector"]) for m in metas]), np.array(vector)
    dist = 1 - stored @ q / (np.linalg.norm(stored, axis=1) * np.linalg.norm(q) + 1e-12)
    return {ids[i]: float(dist[i]) for i in np.argsort(dist, kind="stable")[:n]}


def _hybrid(col, query: str, where: dict | None, k: int) -> list[dict]:
    """Vector search and BM25 over the same filtered chunks, combined into one score.

    A hosted embedding model understands meaning, so its similarity leads and shared words add a little (chosen with
    scripts/evaluate.py). The built-in vectors only see wording, so there the two rankings count equally.
    """
    got = col.get(where=where, include=["documents", "metadatas"])
    if not got["ids"]:
        return []
    ids, docs, metas = got["ids"], got["documents"], got["metadatas"]
    near = _nearest(col, embed([query])[0], where, min(len(ids), max(k * 3, 50)), ids, metas)
    hosted = settings.embeddings == "openai"
    v_rank = _rank(list(near))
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
        score = 1 - near.get(cid, 1.0) + 0.1 * covered if hosted else rrf * 30 + 0.5 * covered
        hits.append({"id": cid, "text": docs[i], "meta": metas[i], "score": score,
                     "matched_vector": cid in v_rank, "matched_keyword": cid in b_rank})
    hits.sort(key=lambda h: -h["score"])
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


def search_history(query: str, k: int = 3, home: bool = False) -> list[dict]:
    """Past claims of the same line: home and building claims, or motor claims. The two are never mixed."""
    index_history()
    col = _col("history")
    got = _hybrid(col, query, {"claim_type": {"$in": HOME_TYPES if home else ["motor_collision"]}}, k)
    return [{"source": "history", "claim_id": h["meta"]["claim_id"], "title": h["meta"]["title"],
             "outcome": h["meta"]["outcome"], "year": h["meta"]["year"], "text": h["text"],
             "score": round(h["score"], 3)} for h in got]


# ---------- what is in the index (so a person can see it) ----------

def describe() -> dict:
    kind = ("OpenAI " + settings.openai_embed_model) if settings.embeddings == "openai" else "local hashing model"
    return {"store": str(Path(settings.files_dir) / "chroma"), "embedding": kind,
            "dimensions": len(embed(["x"])[0]) if settings.embeddings == "openai" else DIM}


def index_counts(case_id: str) -> dict[str, int]:
    """Chunks stored per evidence file for one case."""
    got = _col("evidence").get(where={"case_id": case_id}, include=["metadatas"])
    counts: dict[str, int] = {}
    for m in got["metadatas"]:
        counts[m["evidence_id"]] = counts.get(m["evidence_id"], 0) + 1
    return counts


def chunks_of(evidence_id: str, top: int = 6) -> list[dict]:
    """The stored chunks of one file, each with its vector's strongest numbers (most of a local vector is zero)."""
    got = _col("evidence").get(where={"evidence_id": evidence_id}, include=["documents", "metadatas"])
    rows = []
    for cid, doc, meta in zip(got["ids"], got["documents"], got["metadatas"]):
        if "vector" in meta:
            vals = unpack(meta["vector"])
        else:  # stored before vectors were copied to the metadata
            vals = [float(x) for x in _col("evidence").get(ids=[cid], include=["embeddings"])["embeddings"][0]]
        strongest = sorted(range(len(vals)), key=lambda i: -abs(vals[i]))[:top]
        rows.append({"id": cid, "text": doc, "locator": json.loads(meta["locator"]), "dimensions": len(vals),
                     "nonzero": sum(v != 0 for v in vals),
                     "vector_top": [{"dim": i, "value": round(vals[i], 3)} for i in strongest]})
    return sorted(rows, key=lambda r: int(r["id"].rsplit(":", 1)[1]))
