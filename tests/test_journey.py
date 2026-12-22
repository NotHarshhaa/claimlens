"""The hero scenario end to end: ingest, contradictions, next action, correction, failure, decision, replay."""
import json

from tests.conftest import auth


def upload(client, h, case, sample, kind, name, **extra):
    r = client.post(f"/cases/{case}/evidence", data={"kind": kind, **extra},
                    files={"file": (name, (sample / name).read_bytes())}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def run(client, h):
    return client.post("/admin/run-worker", headers=h).json()


def issues(client, h, case):
    return {i["key"]: i for i in client.get(f"/cases/{case}/issues", headers=h).json()}


def test_full_journey(client, sample):
    ada, sam, otto = auth(client, "ada"), auth(client, "sam"), auth(client, "otto")
    svc = auth(client, "svc-nba")

    # 1. Claim received
    fnol = json.loads((sample / "fnol.json").read_text())
    fnol["claim_number"] += "-JOURNEY"  # unique: other tests also load the sample case
    case = client.post("/cases", json=fnol, headers=ada).json()["case_id"]
    run(client, ada)
    assert {"gap:photo", "gap:estimate", "gap:policy"} <= set(issues(client, ada, case))

    # 2. Evidence ingested (one photo sent twice)
    photos = [upload(client, ada, case, sample, "photo", f"photo_{i}.jpg") for i in (1, 2, 3, 4)]
    dup = upload(client, ada, case, sample, "photo", "photo_1.jpg")
    assert dup["duplicate_of"] == photos[0]["evidence_id"]
    upload(client, ada, case, sample, "photo_damage_tags", "damage_tags.json")
    est1 = upload(client, ada, case, sample, "estimate", "estimate_v1.json")
    upload(client, ada, case, sample, "policy", "policy.json")
    upload(client, ada, case, sample, "witness_statement", "witness_1.txt")
    upload(client, ada, case, sample, "witness_statement", "witness_2.txt")
    run(client, ada)
    before_correction = client.get(f"/cases/{case}/audit", headers=ada).json()[-1]["recorded_at"]

    # 3-5. Events reconstructed, contradictions surfaced
    iss = issues(client, ada, case)
    assert f"temporal:{photos[2]['evidence_id']}" in iss            # photo taken 2 days before loss
    assert f"quantum-parts:{est1['evidence_id']}" in iss            # front bumper not visibly damaged
    assert f"arith:{est1['evidence_id']}" in iss                    # stated 3810, lines add up to 3710
    assert "narrative:weather" in iss                               # dry vs raining
    assert f"duplicate:{dup['evidence_id']}" in iss
    assert {k for k in iss if k.startswith("gap:")} == {"gap:police_report"}   # the one thing not received yet
    tl = client.get(f"/cases/{case}/timeline", headers=ada).json()
    early = [t for t in tl if t["label"] == "Photo taken" and t["time"] < fnol["loss_time"]]
    assert len(early) == 2 and all(t.get("conflict") for t in early)
    assert [t["time"] for t in tl] == sorted(t["time"] for t in tl)

    # 6. Gaps prioritised: the dashcam request ranks first
    ranked = client.get(f"/cases/{case}/next-actions", headers=ada).json()
    top = ranked[0]
    assert top["action_type"] == "request_evidence" and top["params"]["kind"] == "video_metadata"

    # 7. Evidence requested, exactly once, even if the comms hub fails once
    client.post("/admin/faults", json={"system": "comms_hub", "failures": 1, "mode": "lost_response"}, headers=sam)
    a = client.post(f"/cases/{case}/actions", json={"action_type": top["action_type"], "params": top["params"]},
                    headers=svc).json()
    assert a["status"] == "approved"                                # auto-allowed by policy
    again = client.post(f"/cases/{case}/actions", json={"action_type": top["action_type"], "params": top["params"]},
                        headers=ada).json()
    assert again["deduplicated"] is True                            # no duplicate request
    run(client, ada)
    d = client.get("/admin/deliveries", headers=ada).json()
    ref = next(l["ref"] for l in d["ledger"] if l["action_id"] == a["action_id"])
    comms = [x for x in d["deliveries"] if x["system"] == "comms_hub" and x["ref"] == ref]
    assert len(comms) == 1                                          # delivered once despite the retry
    assert client.get(f"/cases/{case}/next-actions", headers=ada).json()[0]["semantic_key"] != top["semantic_key"]

    # Late correction: revised estimate supersedes v1 -> targeted re-evaluation
    upload(client, ada, case, sample, "estimate", "estimate_v2.json", supersedes=est1["evidence_id"])
    run(client, ada)
    iss = issues(client, ada, case)
    assert f"quantum-parts:{est1['evidence_id']}" not in iss        # resolved by the correction
    assert f"arith:{est1['evidence_id']}" not in iss
    st = client.get(f"/cases/{case}", headers=ada).json()
    assert st["evidence"][est1["evidence_id"]]["status"] == "superseded"

    # Partial failure: expert booking fails 3 times -> needs attention -> resume -> done once
    client.post("/admin/faults", json={"system": "expert_panel", "failures": 3, "mode": "error"}, headers=sam)
    exp = client.post(f"/cases/{case}/actions", json={"action_type": "order_expert_inspection",
                      "params": {"cost": 350, "scope": "rear damage"}}, headers=ada).json()
    assert exp["status"] == "pending_approval"
    assert client.post(f"/actions/{exp['action_id']}/approve", json={}, headers=ada).status_code == 403  # own action
    assert client.post(f"/actions/{exp['action_id']}/approve", json={}, headers=sam).status_code == 200
    run(client, ada)
    st = client.get(f"/cases/{case}", headers=ada).json()
    assert st["actions"][exp["action_id"]]["status"] == "failed"
    client.post(f"/actions/{exp['action_id']}/resume", headers=ada)
    run(client, ada)
    st = client.get(f"/cases/{case}", headers=ada).json()
    assert st["actions"][exp["action_id"]]["status"] == "executed"
    d = client.get("/admin/deliveries", headers=ada).json()
    assert len([x for x in d["deliveries"] if x["system"] == "expert_panel"]) == 1

    # Human-owned decisions: automation refused, over-authority refused, human within authority accepted
    body = {"kind": "liability", "outcome": "accept_100", "rationale": "Rear impact confirmed by dashcam metadata",
            "amount": 3150, "evidence_ids": [photos[0]["evidence_id"]]}
    assert client.post(f"/cases/{case}/decisions", json=body, headers=svc).status_code == 403
    assert client.post(f"/cases/{case}/actions", json={"action_type": "decision.settlement", "params": {}},
                       headers=svc).status_code == 403
    assert client.post(f"/cases/{case}/decisions", json={**body, "amount": 20000}, headers=ada).status_code == 403
    assert client.post(f"/cases/{case}/decisions", json=body, headers=sam).status_code == 201

    # Payment without a settlement decision is refused by the gateway
    pay = client.post(f"/cases/{case}/actions", json={"action_type": "payment.release",
                      "params": {"amount": 3150}}, headers=ada).json()
    client.post(f"/actions/{pay['action_id']}/approve", json={}, headers=sam)
    run(client, ada)
    assert client.get(f"/cases/{case}", headers=ada).json()["actions"][pay["action_id"]]["status"] != "executed"
    assert pay["action_id"] not in {x["action_id"] for x in client.get("/admin/deliveries", headers=ada).json()["ledger"]}

    # Audit: chain verifies, labels are present, and as-of replay shows the earlier state
    assert client.get(f"/cases/{case}/audit/verify", headers=otto).json()["ok"] is True
    types = {e["epistemic_type"] for e in client.get(f"/cases/{case}/audit", headers=otto).json()}
    assert types == {"RECORDED_FACT", "AI_INFERENCE", "USER_INPUT", "AUTOMATED_ACTION", "HUMAN_DECISION"}
    past = client.get(f"/cases/{case}", params={"as_of": before_correction}, headers=otto).json()
    assert past["evidence"][est1["evidence_id"]]["status"] == "active"
    assert f"quantum-parts:{est1['evidence_id']}" in {k for k, v in past["issues"].items() if v["status"] == "open"}
    assert client.post("/cases", json={**fnol, "claim_number": "X"}, headers=otto).status_code == 403  # read-only


def test_ai_extraction_drops_uncited_facts(client):
    from app.ai import extract_text_facts
    from app.db import session_scope

    with session_scope() as s:
        facts, prov = extract_text_facts(s, "It was raining at 18:45.", "f" * 64)
    assert {f["field"] for f in facts} == {"weather", "event_time"}
    assert all(f["locator"]["char_span"] for f in facts) and prov["model"] == "mock-regex"
