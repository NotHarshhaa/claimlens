"""Focused tests for hardening improvements on the feature branch."""
import pytest

from app import agents, auth, config, services
from app.db import session_scope
from app.models import ActionIndex
from tests.conftest import auth as auth_header


def test_request_id_header_is_generated_and_propagated(client):
    r1 = client.get("/health")
    assert r1.status_code == 200
    assert r1.headers.get("X-Request-ID")

    r2 = client.get("/health", headers={"X-Request-ID": "req-custom-123"})
    assert r2.status_code == 200
    assert r2.headers["X-Request-ID"] == "req-custom-123"


def test_production_security_guard_rejects_default_secret():
    prod = config.Settings(app_env="production", jwt_secret=config.DEFAULT_JWT_SECRET)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        prod.validate_security()
    assert prod.allow_demo_auth is False

    safe_prod = config.Settings(app_env="production", jwt_secret="a-strong-random-secret-for-prod")
    safe_prod.validate_security()


def test_demo_auth_can_be_disabled(client, monkeypatch):
    monkeypatch.setattr(auth, "settings", config.Settings(app_env="production", jwt_secret="strong-secret"))
    r = client.post("/auth/token", json={"user_id": "ada"})
    assert r.status_code == 403


def test_action_index_maps_proposed_actions(client):
    ada = auth_header(client, "ada")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    act = client.post(f"/cases/{case}/actions", headers=ada,
                      json={"action_type": "escalate_to_siu_review", "params": {"reason": "check"}}).json()
    action_id = act["action_id"]
    with session_scope() as s:
        row = s.get(ActionIndex, action_id)
        assert row is not None and row.case_id == case
        found_case, found_action = services.find_action(s, action_id)
        assert found_case == case and found_action["action_id"] == action_id


def test_policy_agent_reuses_upstream_issues_and_hypotheses(monkeypatch):
    calls = {"rules": 0, "hyp": 0}
    orig_rules = agents.rules.evaluate
    orig_hyp = agents.hyp.assess

    def count_rules(st):
        calls["rules"] += 1
        return orig_rules(st)

    def count_hyp(st):
        calls["hyp"] += 1
        return orig_hyp(st)

    monkeypatch.setattr(agents.rules, "evaluate", count_rules)
    monkeypatch.setattr(agents.hyp, "assess", count_hyp)

    st = {"case": {"claim_type": "motor_collision", "loss_time": "2026-03-03T18:40:00"},
          "evidence": {}, "facts": [], "inferences": [], "issues": {}, "actions": {},
          "decisions": [], "notes": [], "review_required": [], "hypotheses": {}, "agents": {}}
    out = agents.investigate("case_unit", st, "run_1")
    assert [t["agent"] for t in out["trace"]] == ["evidence", "contradiction", "gap", "hypotheses", "policy", "next_action"]
    assert calls["rules"] == 1
    assert calls["hyp"] == 1


# ---------- limits cannot be dodged with odd or missing amounts ----------

@pytest.fixture
def case(client):
    return client.post("/admin/load-sample", headers=auth_header(client, "ada")).json()["case_id"]


@pytest.mark.parametrize("amount", [None, -5, "NaN", "Infinity", 10_000.01])
def test_settlement_needs_a_real_amount_within_authority(client, case, amount):
    ada = auth_header(client, "ada")
    body = {"kind": "settlement", "outcome": "approve", "rationale": "x", "amount": amount}
    assert client.post(f"/cases/{case}/decisions", json=body, headers=ada).status_code == 403
    st = client.get(f"/cases/{case}", headers=ada)
    assert st.status_code == 200 and st.json()["decisions"] == []


@pytest.mark.parametrize("params", [{}, {"cost": -1}, {"cost": "NaN"}, {"cost": "abc"}, {"cost": True}])
def test_inspection_cost_must_be_a_real_number(client, case, params):
    r = client.post(f"/cases/{case}/actions", headers=auth_header(client, "ada"),
                    json={"action_type": "order_expert_inspection", "params": params})
    assert r.status_code == 400


def test_nan_cannot_make_a_case_unreadable(client, case):
    ada = auth_header(client, "ada")
    r = client.post(f"/cases/{case}/actions", headers={**ada, "Content-Type": "application/json"},
                    content='{"action_type": "notify_party", "params": {"x": NaN}}')
    assert r.status_code == 400
    assert client.get(f"/cases/{case}", headers=ada).status_code == 200


def test_one_settlement_cannot_be_paid_twice_in_parts(client, case):
    ada, sam = auth_header(client, "ada"), auth_header(client, "sam")
    assert client.post(f"/cases/{case}/decisions", headers=ada, json={
        "kind": "settlement", "outcome": "approve", "rationale": "x", "amount": 3000}).status_code == 201
    status = []
    for amount in (2000, 1500, 1000):
        a = client.post(f"/cases/{case}/actions", headers=ada,
                        json={"action_type": "payment.release", "params": {"amount": amount}}).json()["action_id"]
        assert client.post(f"/actions/{a}/approve", headers=sam, json={}).status_code == 200
        client.post("/admin/run-worker", headers=sam)
        status.append(client.get(f"/cases/{case}", headers=ada).json()["actions"][a]["status"])
    assert status[0] == "executed" and status[1] != "executed" and status[2] == "executed"


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers["X-Frame-Options"] == "DENY" and "default-src 'self'" in r.headers["Content-Security-Policy"]


def test_security_check_script_passes():
    import subprocess
    import sys
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "scripts" / "security_check.py"
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
