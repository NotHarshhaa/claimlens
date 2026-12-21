"""The demo endpoints the web UI relies on: load sample, late evidence, approvals inbox, file download."""
from tests.conftest import auth


def test_sample_case_and_late_evidence(client):
    ada, otto = auth(client, "ada"), auth(client, "otto")

    assert client.post("/admin/load-sample", headers=otto).status_code == 403  # auditor is read-only
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    keys = {i["key"] for i in client.get(f"/cases/{case}/issues", headers=ada).json()}
    assert any(k.startswith("arith:") for k in keys)

    st = client.get(f"/cases/{case}", headers=ada).json()
    v1 = next(e for e in st["evidence"].values() if e["kind"] == "estimate")
    assert client.get(f"/evidence/{v1['evidence_id']}/file", headers=otto).status_code == 200

    assert client.post(f"/cases/{case}/sample-evidence", json={"name": "nope.json"}, headers=ada).status_code == 400
    v2 = client.post(f"/cases/{case}/sample-evidence", json={"name": "estimate_v2.json"}, headers=ada).json()
    st = client.get(f"/cases/{case}", headers=ada).json()
    assert st["evidence"][v1["evidence_id"]]["status"] == "superseded"
    assert st["evidence"][v2["evidence_id"]]["status"] == "active"
    open_keys = {i["key"] for i in client.get(f"/cases/{case}/issues", headers=ada).json() if i["status"] == "open"}
    assert not any(k.startswith("arith:") for k in open_keys)

    assert isinstance(client.get("/approvals", headers=otto).json(), list)


def test_every_suggested_action_is_in_the_policy_catalogue(client):
    """A next-best action the UI offers must never be refused as unknown when proposed."""
    import re
    from pathlib import Path

    from app.policy import evaluate_action

    rules = (Path(__file__).resolve().parents[1] / "app" / "rules.py").read_text()
    for action_type in set(re.findall(r'"action_type": "([a-z_.]+)"', rules)):
        assert evaluate_action(action_type, {}, {})["verdict"] != "forbidden", action_type


def test_weather_lookup_can_be_proposed(client):
    ada = auth(client, "ada")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    r = client.post(f"/cases/{case}/actions", json={"action_type": "run_analysis",
                    "params": {"analysis": "weather_lookup"}}, headers=ada)
    assert r.status_code < 300, r.text
    client.post("/admin/run-worker", headers=ada)
    st = client.get(f"/cases/{case}", headers=ada).json()
    assert any(a["action_type"] == "run_analysis" and a["status"] == "executed" for a in st["actions"].values())


def test_failed_action_is_not_suggested_again(client):
    ada, sam = auth(client, "ada"), auth(client, "sam")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    client.post("/admin/faults", json={"system": "analysis", "failures": 3, "mode": "lost_response"}, headers=sam)
    client.post(f"/cases/{case}/actions", json={"action_type": "run_analysis",
                "params": {"analysis": "weather_lookup"}}, headers=ada)
    client.post("/admin/run-worker", headers=ada)
    st = client.get(f"/cases/{case}", headers=ada).json()
    assert any(a["action_type"] == "run_analysis" and a["status"] == "failed" for a in st["actions"].values())
    nxt = client.get(f"/cases/{case}/next-actions", headers=ada).json()
    assert all(r["action_type"] != "run_analysis" for r in nxt)
    dup = client.post(f"/cases/{case}/actions", json={"action_type": "run_analysis",
                      "params": {"analysis": "weather_lookup"}}, headers=ada).json()
    assert dup.get("deduplicated") is True
