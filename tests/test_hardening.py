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
