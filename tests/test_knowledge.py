"""The shared knowledge base: committed chunks and vectors, kept in step with the documents. No network, no key."""
import dataclasses
import json
import subprocess
import sys

import pytest

from app import ai, chat, knowledge, rag
from app.config import settings
from tests.conftest import ROOT, auth

GUIDE = "# Hail damage\n\nHail dents need a paintless repair quote.\n\n# Towing\n\nTowing is capped at 90 pounds per incident.\n"


@pytest.fixture
def folder(monkeypatch, tmp_path):
    """An empty knowledge folder and an empty ChromaDB for one test."""
    (tmp_path / "documents").mkdir()
    mine = dataclasses.replace(settings, knowledge_dir=str(tmp_path), files_dir=str(tmp_path / "files"))
    for module in (knowledge, rag):
        monkeypatch.setattr(module, "settings", mine)
    monkeypatch.setattr(rag, "_client", None)
    monkeypatch.setattr(knowledge, "_synced", None)
    return tmp_path / "documents"


def hosted(monkeypatch):
    mine = dataclasses.replace(knowledge.settings, embeddings="openai", openai_embed_model="test-model", ai_cache_dir="")
    for module in (knowledge, rag):
        monkeypatch.setattr(module, "settings", mine)
    asked = []
    monkeypatch.setattr(rag, "_vectors", {})
    monkeypatch.setattr(rag, "_request_embeddings", lambda texts: asked.extend(texts) or rag._hash_embed(texts))
    return asked


def test_changes_to_documents_reach_search(folder):
    assert knowledge.search("towing") == []
    (folder / "guide.md").write_text(GUIDE, encoding="utf-8")
    top = knowledge.search("towing cap")[0]
    assert top["filename"] == "guide.md" and top["text"] == "# Towing Towing is capped at 90 pounds per incident." and top["locator"] == {}
    (folder / "guide.md").write_text("Towing is capped at 120 pounds.", encoding="utf-8")
    assert [h["text"] for h in knowledge.search("towing cap")] == ["Towing is capped at 120 pounds."]
    (folder / "other.txt").write_text("Glass claims.", encoding="utf-8")
    (folder / "guide.md").unlink()
    assert {h["filename"] for h in knowledge.search("towing glass")} == {"other.txt"}


def test_pdf_chunks_name_their_page_and_clause(folder, sample):
    (folder / "wording.pdf").write_bytes((sample / "policy_wording.pdf").read_bytes())
    top = knowledge.search("damage that existed before the loss")[0]
    assert top["locator"]["clause"] == "2.1" and top["locator"]["page"] >= 1


def test_a_long_paragraph_is_split(folder):
    (folder / "long.txt").write_text("This sentence is repeated to fill space. " * 60, encoding="utf-8")
    parts = knowledge.make_chunks(folder / "long.txt")
    assert len(parts) > 3 and max(len(p["text"]) for p in parts) < 700


def test_committed_vectors_are_not_paid_for_again(folder, monkeypatch):
    asked = hosted(monkeypatch)
    (folder / "guide.md").write_text(GUIDE, encoding="utf-8")
    knowledge.build(folder / "guide.md")
    assert len(asked) == 2 and "Towing is capped" in knowledge.chunk_file("guide.md").read_text(encoding="utf-8")
    asked.clear()
    rag._vectors.clear()  # as on another computer
    assert "Towing" in knowledge.search("towing cap")[0]["text"]
    assert asked == ["towing cap"]  # only the question


def test_an_edit_only_pays_for_the_passage_that_changed(folder, monkeypatch):
    asked = hosted(monkeypatch)
    doc = folder / "guide.md"
    doc.write_text("> Synthetic note.\n\n" + GUIDE, encoding="utf-8")
    assert len(knowledge.build(doc)["chunks"]) == 2  # the note is not indexed
    asked.clear()
    rag._vectors.clear()
    doc.write_text(GUIDE.replace("90", "120"), encoding="utf-8")
    knowledge.build(doc)
    assert asked == ["# Towing Towing is capped at 120 pounds per incident."]


def test_stale_or_damaged_chunks_are_ignored(folder):
    doc = folder / "guide.md"
    doc.write_text(GUIDE, encoding="utf-8")
    knowledge.build(doc)
    doc.write_text("New wording.", encoding="utf-8")
    assert knowledge.saved(doc) is None and knowledge.search("wording")[0]["text"] == "New wording."
    knowledge.chunk_file(doc.name).write_text("{broken", encoding="utf-8")
    assert knowledge.saved(doc) is None


def test_one_unreadable_document_does_not_stop_the_others(folder):
    (folder / "broken.pdf").write_bytes(b"not a pdf")
    (folder / "guide.md").write_text(GUIDE, encoding="utf-8")
    assert knowledge.search("towing")[0]["filename"] == "guide.md"


def test_search_survives_a_broken_chromadb_index(folder, monkeypatch):
    """ChromaDB sometimes cannot load a small index. The stored vectors must then give the same results."""
    import chromadb
    (folder / "guide.md").write_text(GUIDE, encoding="utf-8")
    (folder / "other.md").write_text("# Glass\n\nWindscreen chips can be filled.\n", encoding="utf-8")
    before = knowledge.search("towing cap")

    def broken(*_a, **_k):
        raise chromadb.errors.InternalError("Error creating hnsw segment reader: Nothing found on disk")
    monkeypatch.setattr(chromadb.Collection, "query", broken)
    after = knowledge.search("towing cap")
    assert [h["text"] for h in after] == [h["text"] for h in before]
    assert [h["score"] for h in after] == pytest.approx([h["score"] for h in before], abs=0.002)


def test_chat_and_search_cite_the_knowledge_base(client, folder, monkeypatch):
    (folder / "guide.md").write_text(GUIDE, encoding="utf-8")
    ada = auth(client, "ada")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    hits = client.post(f"/cases/{case}/search", headers=ada, json={"query": "towing cap", "scope": "knowledge"}).json()["hits"]
    assert hits[0]["source"] == "knowledge"

    def model(_system, message):
        blocks = message.split('<source n="')[1:]
        n = next(i for i, b in enumerate(blocks, 1) if "Towing is capped" in b)
        return ai.ChatReply(found=True, answer=f"General guidance caps towing [{n}].",
                            citations=[ai.Citation(source=n, quote="Towing is capped at 90 pounds")]), "fake-model"
    monkeypatch.setattr(ai, "chat", model)
    monkeypatch.setattr(chat, "settings", dataclasses.replace(chat.settings, ai_mode="openai"))
    r = client.post(f"/cases/{case}/chat", headers=ada, json={"question": "Is towing capped?"}).json()
    assert r["grounded"] and [(c["kind"], c["label"]) for c in r["citations"]] == [("knowledge", "Knowledge base: guide.md")]


def test_the_committed_knowledge_base_is_up_to_date(monkeypatch):
    """Fails when a document was added or changed without running scripts/build_knowledge.py."""
    mine = dataclasses.replace(settings, knowledge_dir=str(ROOT / "knowledge"))
    monkeypatch.setattr(knowledge, "settings", mine)
    docs = knowledge.documents()
    assert [p.name for p in docs if knowledge.saved(p) is None] == []
    assert {f.name for f in (ROOT / "knowledge" / "chunks").glob("*.json")} == {f"{p.name}.json" for p in docs}
    for p in docs:
        assert json.loads(knowledge.chunk_file(p.name).read_text(encoding="utf-8"))["chunks"], f"{p.name} has no text"


def test_the_golden_questions_match_the_documents(monkeypatch):
    """Editing a document must not leave evals/dataset.json expecting a passage that is gone."""
    monkeypatch.setattr(knowledge, "settings", dataclasses.replace(settings, knowledge_dir=str(ROOT / "knowledge")))
    text = {p.name: [c["text"] for c in knowledge.make_chunks(p)] for p in knowledge.documents()}
    questions = json.loads((ROOT / "evals" / "dataset.json").read_text(encoding="utf-8"))["knowledge"]
    assert [x["q"] for x in questions if "file" in x and not any(x["text"] in c for c in text.get(x["file"], []))] == []


def test_the_build_command_runs(folder):
    import os
    (folder / "guide.md").write_text(GUIDE, encoding="utf-8")
    env = {**os.environ, "KNOWLEDGE_DIR": str(folder.parent)}
    code = ("import sys, runpy; sys.path.insert(0, '.'); import start; start.read_env_file = lambda: {}; "
            "sys.argv = ['build_knowledge.py']; runpy.run_path('scripts/build_knowledge.py', run_name='__main__')")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**env, "EMBEDDINGS": "local"}, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "guide.md: 2 chunks" in r.stdout, r.stdout + r.stderr
