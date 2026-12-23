"""Competing hypotheses: weighed against evidence, logged when they change, reviewed by people, never a decision."""
from tests.conftest import auth


def _hyps(client, case, h):
    return {x["id"]: x for x in client.get(f"/cases/{case}/hypotheses", headers=h).json()}


def test_hypotheses_move_with_evidence_and_steer_next_actions(client):
    ada = auth(client, "ada")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    client.post("/admin/run-worker", headers=ada)

    hy = _hyps(client, case, ada)
    assert set(hy) == {"H1", "H2", "H3"}
    assert all("fraud" not in (x["title"] + x["statement"]).lower() for x in hy.values())
    assert hy["H1"]["level"] == "contested"           # early photos weigh against "as reported"
    assert hy["H2"]["level"] == "some_support"
    assert hy["H3"]["level"] == "some_support"        # v1 estimate: bad arithmetic and an extra part
    assert any(a["effect"] == "weakens" and a["evidence_id"] for a in hy["H1"]["assessments"])

    ranked = client.get(f"/cases/{case}/next-actions", headers=ada).json()
    assert ranked[0]["params"].get("kind") == "video_metadata"
    assert ranked[0]["tests_hypotheses"] == ["H1", "H2"]
    assert ranked[1]["params"].get("kind") == "estimate"
    assert any(r["action_type"] == "order_expert_inspection" for r in ranked)

    client.post(f"/cases/{case}/actions", json={"action_type": "request_evidence",
                "params": {"kind": "video_metadata", "from": "claimant"}}, headers=ada)
    client.post("/admin/run-worker", headers=ada)
    assert _hyps(client, case, ada)["H2"]["awaiting"]

    client.post(f"/cases/{case}/sample-evidence", json={"name": "dashcam_meta.json"}, headers=ada)
    client.post(f"/cases/{case}/sample-evidence", json={"name": "estimate_v2.json"}, headers=ada)
    client.post("/admin/run-worker", headers=ada)
    hy = _hyps(client, case, ada)
    ranked = client.get(f"/cases/{case}/next-actions", headers=ada).json()
    kinds = [r["params"].get("kind") for r in ranked]
    assert "video_metadata" not in kinds and "photo" in kinds  # the dashcam is here: check the photo dates instead
    assert not hy["H2"]["awaiting"]
    assert any("Dashcam" in a["reason"] and a["weight"] == 2 for a in hy["H1"]["assessments"])
    assert hy["H3"]["level"] == "contradicted"
    last = hy["H3"]["history"][-1]
    assert (last["from_level"], last["to_level"]) == ("some_support", "contradicted") and last["removed"]

    audit = client.get(f"/cases/{case}/audit", headers=ada).json()
    upd = [e for e in audit if e["type"] == "hypothesis.updated"]
    assert upd and all(e["epistemic_type"] == "AI_INFERENCE" for e in upd)

    # Replaying the past shows the hypotheses as they were then.
    before = upd[0]["recorded_at"]
    old = {x["id"]: x for x in client.get(f"/cases/{case}/hypotheses", params={"as_of": before}, headers=ada).json()}
    assert old.get("H3", {}).get("level") != "contradicted"
    assert len(old) < 3 or old != hy


def test_hypothesis_review_is_user_input_and_role_checked(client):
    ada, otto = auth(client, "ada"), auth(client, "otto")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    client.post("/admin/run-worker", headers=ada)
    body = {"status": "set_aside", "reason": "corrected estimate matches damage"}
    assert client.post(f"/cases/{case}/hypotheses/H3/review", json=body, headers=otto).status_code == 403
    assert client.post(f"/cases/{case}/hypotheses/H9/review", json=body, headers=ada).status_code == 404
    assert client.post(f"/cases/{case}/hypotheses/H3/review", json={"status": "guilty", "reason": "x"},
                       headers=ada).status_code == 422
    assert client.post(f"/cases/{case}/hypotheses/H3/review", json=body, headers=ada).status_code == 201
    h3 = _hyps(client, case, ada)["H3"]
    assert h3["review"]["status"] == "set_aside" and h3["review"]["actor"] == "ada"
    ev = [e for e in client.get(f"/cases/{case}/audit", headers=ada).json() if e["type"] == "hypothesis.reviewed"]
    assert ev[0]["epistemic_type"] == "USER_INPUT"
    assert client.get(f"/cases/{case}", headers=ada).json()["decisions"] == []
