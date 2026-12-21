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
