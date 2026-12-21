"""Retrieval with citations, the multi-agent investigation, and the new document types (PDF, video)."""
from tests.conftest import auth


def _case(client, h):
    case = client.post("/admin/load-sample", headers=h).json()["case_id"]
    return case


def _late(client, h, case, *names):
    for n in names:
        assert client.post(f"/cases/{case}/sample-evidence", json={"name": n}, headers=h).status_code == 201, n


def _open(client, h, case):
    return {i["key"].split(":")[0]: i for i in client.get(f"/cases/{case}/issues", headers=h).json()}


def test_policy_wording_is_retrieved_with_a_citation(client):
    ada = auth(client, "ada")
    case = _case(client, ada)
    hits = client.post(f"/cases/{case}/search", json={"query": "pre-existing damage exclusion", "scope": "policy"},
                       headers=ada).json()["hits"]
    top = hits[0]
    assert top["filename"] == "policy_wording.pdf" and top["locator"]["clause"] == "2.1"
    assert "pre-existing" in top["text"] and top["evidence_id"].startswith("evv_")
    assert set(top["matched"]) == {"meaning", "keywords"}      # both halves of the hybrid search agreed

    time_limit = client.post(f"/cases/{case}/search", json={"query": "how many days to tell you about a loss",
                             "scope": "policy"}, headers=ada).json()["hits"][0]
    assert time_limit["locator"]["clause"] == "3.1"
    # Case isolation: nothing from another case, even with the same words.
    other = _case(client, ada)
    ids = {h["evidence_id"] for h in client.post(f"/cases/{other}/search", json={"query": "pre-existing damage"},
                                                 headers=ada).json()["hits"]}
    mine = {e["evidence_id"] for e in client.get(f"/cases/{other}", headers=ada).json()["evidence"].values()}
    assert ids and ids <= mine
    assert client.post(f"/cases/{case}/search", json={"query": "x", "scope": "everywhere"}, headers=ada).status_code == 422


def test_search_does_not_cite_superseded_files(client):
    ada = auth(client, "ada")
    case = _case(client, ada)
    q = {"query": "estimate front bumper 690", "scope": "case"}
    before = client.post(f"/cases/{case}/search", json=q, headers=ada).json()["hits"]
    assert any(h["filename"] == "estimate_v1.json" for h in before)
    _late(client, ada, case, "estimate_v2.json")
    after = client.post(f"/cases/{case}/search", json=q, headers=ada).json()["hits"]
    assert not any(h["filename"] == "estimate_v1.json" for h in after)


def test_late_pdfs_and_video_change_the_picture(client):
    ada = auth(client, "ada")
    case = _case(client, ada)
    first = _open(client, ada, case)
    assert "gap" in first and not {"report-date", "vehicle-reg"} & set(first)

    _late(client, ada, case, "police_report.pdf", "invoice_v1.pdf", "expert_report.pdf", "dashcam.mp4")
    st = client.get(f"/cases/{case}", headers=ada).json()
    facts = {(f["field"], str(f["value"])) for f in st["facts"]}
    assert ("police_incident_date", "2026-03-04") in facts and ("vehicle_registration", "AB12 CDF") in facts
    assert ("expert_pre_existing_parts", "['front_bumper']") in facts
    assert ("video_frame_count", "30") in facts and ("video_resolution", "160x120") in facts
    quote = next(f for f in st["facts"] if f["field"] == "police_incident_date")
    assert "Incident date" in quote["quote"] and quote["locator"]["page"] == 1

    now = _open(client, ada, case)
    assert "gap" not in now                                    # the police report arrived
    assert now["report-date"]["severity"] == "high"            # but it says 4 March, not 3 March
    assert now["vehicle-reg"]["detail"]["found"] == "AB12 CDF"

    hy = {x["id"]: x for x in client.get(f"/cases/{case}/hypotheses", headers=ada).json()}
    assert any("Expert finds pre-existing" in a["reason"] for a in hy["H2"]["assessments"])
    assert any("different date" in a["reason"] for a in hy["H1"]["assessments"])

    clauses = client.get(f"/cases/{case}/policy-clauses", headers=ada).json()["policy_clauses"]
    by_topic = {c["topic"]: c for c in clauses}
    assert by_topic["pre_existing_damage"]["clause"] == "2.1"
    assert by_topic["vehicle_on_schedule"]["clause"] == "2.3"
    assert by_topic["information_accuracy"]["clause"] == "3.4"
    assert all(c["filename"] == "policy_wording.pdf" for c in clauses)


def test_agents_run_in_order_and_are_recorded(client):
    ada = auth(client, "ada")
    case = _case(client, ada)
    run = client.get(f"/cases/{case}/agent-run", headers=ada).json()
    assert [t["agent"] for t in run["trace"]] == ["evidence", "policy", "contradiction", "gap", "hypotheses", "next_action"]
    assert run["next_action"]["params"]["kind"] == "video_metadata"
    assert "missing: police_report" in next(t for t in run["trace"] if t["agent"] == "gap")["summary"]
    ev = [e for e in client.get(f"/cases/{case}/audit", headers=ada).json() if e["type"] == "agents.ran"]
    assert ev and all(e["epistemic_type"] == "AI_INFERENCE" for e in ev)
    # Re-running with nothing new does not add noise to the audit log.
    n = len(client.get(f"/cases/{case}/audit", headers=ada).json())
    client.post("/admin/run-worker", headers=ada)
    assert len(client.get(f"/cases/{case}/audit", headers=ada).json()) == n


def test_similar_past_claims(client):
    ada = auth(client, "ada")
    case = _case(client, ada)
    _late(client, ada, case, "expert_report.pdf")
    hits = client.get(f"/cases/{case}/similar-claims", headers=ada).json()
    assert hits and all(h["claim_id"].startswith("HIST-") for h in hits)
    assert any("pre-existing" in h["outcome"] for h in hits)
    assert client.post(f"/cases/{case}/search", json={"query": "invoice uploaded twice", "scope": "history"},
                       headers=ada).json()["hits"][0]["claim_id"] == "HIST-2023-0877"


def test_duplicate_invoice_is_kept_but_not_counted_twice(client):
    ada = auth(client, "ada")
    case = _case(client, ada)
    _late(client, ada, case, "invoice_v1.pdf", "invoice_v1.pdf")
    st = client.get(f"/cases/{case}", headers=ada).json()
    inv = [e for e in st["evidence"].values() if e["kind"] == "invoice"]
    assert sorted(e["status"] for e in inv) == ["active", "duplicate"]
    assert sum(f["field"] == "invoice_total" and f["status"] == "current" for f in st["facts"]) == 1
    assert "duplicate" in _open(client, ada, case)
