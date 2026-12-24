"""The public demo: visitors must not reach each other, the server or the AI budget."""
import dataclasses
import subprocess
import sys

import jwt
import pytest
from fastapi.routing import APIRoute

from app import auth, config, guardrails, main, public_demo
from tests.conftest import auth as normal_auth

SECRET = "a-secret-that-only-this-test-knows-1234"


@pytest.fixture
def demo(client, monkeypatch):
    on = dataclasses.replace(config.settings, public_demo=True, jwt_secret=SECRET)
    for module in (auth, main, public_demo):
        monkeypatch.setattr(module, "settings", on)
    monkeypatch.setattr(public_demo, "_used", public_demo.Counter())
    monkeypatch.setattr(public_demo, "_recent", public_demo.deque())
    return client


def visit(c, user="ada", headers=None):
    return {"Authorization": "Bearer " + c.post("/auth/token", json={"user_id": user}, headers=headers or {}).json()["access_token"]}


def load(c, h):
    r = c.post("/admin/load-sample", headers=h)
    assert r.status_code == 201, r.text
    return r.json()["case_id"]


def test_every_endpoint_hides_other_visitors_claims(demo):
    """Goes through every endpoint there is, so a new one cannot be forgotten."""
    ann, bob = visit(demo), visit(demo)
    case, mine = load(demo, ann), load(demo, bob)
    evidence = next(iter(demo.get(f"/cases/{case}", headers=ann).json()["evidence"]))
    action = demo.post(f"/cases/{case}/actions", headers=ann, json={"action_type": "escalate_to_siu_review", "params": {"reason": "look"}}).json()["action_id"]
    before = len(demo.get(f"/cases/{case}/audit", headers=ann).json())
    tried = 0
    for r in main.app.routes:
        if not isinstance(r, APIRoute) or "{" not in r.path:
            continue
        for method in r.methods:
            path = r.path.format(case_id=case, evidence_id=evidence, action_id=action, hid="H1")
            got = demo.request(method, path, headers=bob, json={})
            blocked = f"{method} {r.path}" not in public_demo.ALLOWED
            assert got.status_code == (403 if blocked else 404), (method, path, got.status_code)
            tried += 1
    assert tried > 35
    assert demo.get(f"/cases/{mine}/index/{evidence}", headers=bob).status_code == 404   # their file through my claim
    assert demo.get(f"/evidence/{evidence}/file", headers=ann).status_code == 200
    assert len(demo.get(f"/cases/{case}/audit", headers=ann).json()) == before           # and nothing was written


def test_lists_show_only_the_visitors_own_claims(demo):
    old = demo.get("/cases", headers=visit(demo)).json()
    assert old == []                                                                      # claims from outside the demo stay hidden too
    ann, bob = visit(demo), visit(demo)
    case = load(demo, ann)
    for action in ({"action_type": "order_expert_inspection", "params": {"cost": 900}}, {"action_type": "run_analysis", "params": {"analysis": "weather_lookup"}}):
        assert demo.post(f"/cases/{case}/actions", headers=ann, json=action).status_code == 201
    demo.post("/admin/run-worker", headers=ann)
    assert [c["case_id"] for c in demo.get("/cases", headers=ann).json()] == [case]
    assert demo.get("/queue?scope=all", headers=ann).json()["total"] == 1
    assert demo.get("/queue?scope=all", headers=bob).json()["total"] == 0
    assert demo.get("/cases", headers=bob).json() == demo.get("/approvals", headers=bob).json() == []
    assert demo.get("/admin/deliveries", headers=bob).json() == {"deliveries": [], "ledger": []}
    assert [a["case_id"] for a in demo.get("/approvals", headers=ann).json()] == [case]    # one waits for approval, one was done
    done = demo.get("/admin/deliveries", headers=ann).json()
    assert len(done["ledger"]) == len(done["deliveries"]) == 1


def test_switching_role_keeps_the_visit_and_a_fresh_sign_in_does_not(demo):
    ada = visit(demo)
    case = load(demo, ada)
    sam = visit(demo, "sam", ada)
    assert demo.get(f"/cases/{case}", headers=sam).status_code == 200
    assert demo.get(f"/cases/{case}", headers=visit(demo, "sam")).status_code == 404


def test_forged_or_plain_tokens_do_not_choose_a_visitor(demo):
    ann = visit(demo)
    case = load(demo, ann)
    claims = jwt.decode(ann["Authorization"][7:], SECRET, algorithms=["HS256"])
    forged = {"Authorization": "Bearer " + jwt.encode(claims, config.DEFAULT_JWT_SECRET, algorithm="HS256")}
    assert demo.get(f"/cases/{case}", headers=forged).status_code == 401
    assert demo.get(f"/cases/{case}", headers=visit(demo, headers=forged)).status_code == 404
    del claims["visitor"]
    assert demo.get("/cases", headers={"Authorization": "Bearer " + jwt.encode(claims, SECRET, algorithm="HS256")}).status_code == 401


def test_uploads_new_claims_and_controls_are_off(demo):
    sam = visit(demo, "sam")
    case = load(demo, sam)
    r = demo.post(f"/cases/{case}/evidence", headers=sam, data={"kind": "witness_statement"}, files={"file": ("a.txt", b"hello")})
    assert r.status_code == 403 and "public demo" in r.json()["detail"]
    assert demo.post("/cases", headers=sam, json={}).status_code == 403
    assert demo.post("/admin/faults", headers=sam, json={"system": "payments"}).status_code == 403
    assert demo.get("/metrics").status_code == 403
    assert demo.post(f"/cases/{case}/sample-evidence", headers=sam, json={"name": "estimate_v2.json"}).status_code == 201


def test_each_visitor_has_a_limit_and_so_has_the_demo(demo, monkeypatch):
    monkeypatch.setitem(public_demo.TOTAL, "POST /admin/load-sample", (1, "claims"))
    ann = visit(demo)
    load(demo, ann)
    r = demo.post("/admin/load-sample", headers=visit(demo, "sam", ann))                  # another role is the same visitor
    assert r.status_code == 429 and "all 1 claims" in r.json()["detail"]
    monkeypatch.setattr(public_demo, "CHANGES_PER_MINUTE", 1)
    assert demo.post("/admin/run-worker", headers=ann).status_code == 429
    monkeypatch.setattr(public_demo, "MAX_CLAIMS", 1)
    assert demo.post("/admin/load-sample", headers=visit(demo)).status_code == 503


def test_signing_in_again_does_not_get_round_the_limit(demo, monkeypatch):
    monkeypatch.setattr(public_demo, "ALL_PER_MINUTE", 5)
    codes = [demo.post("/admin/run-worker", headers=visit(demo)).status_code for _ in range(8)]
    assert codes == [200] * 5 + [429] * 3
    assert len(public_demo._recent) == 5                                                   # and new visitors do not fill the memory
    monkeypatch.setattr(public_demo.time, "monotonic", lambda now=public_demo.time.monotonic(): now + 61)
    assert demo.post("/admin/run-worker", headers=visit(demo)).status_code == 200


def test_one_visitors_questions_do_not_slow_another(demo, monkeypatch):
    monkeypatch.setattr(guardrails, "settings", dataclasses.replace(guardrails.settings, rate_limit=True))
    monkeypatch.setitem(guardrails.PER_MINUTE, "question", 1)
    monkeypatch.setattr(guardrails, "_recent", guardrails.defaultdict(guardrails.deque))
    codes = []
    for h in (visit(demo), visit(demo)):
        case = load(demo, h)
        codes += [demo.post(f"/cases/{case}/chat", headers=h, json={"question": "Why?"}).status_code for _ in range(2)]
    assert codes == [503, 429, 503, 429]  # 503: the tests run without an AI


def test_unsafe_settings_stop_the_start():
    good = {"public_demo": True, "jwt_secret": SECRET, "email_mode": "off", "rate_limit": True, "mask_personal_data": True, "ai_daily_calls": 300}
    config.Settings(**good).validate_security()
    assert config.Settings(**good, app_env="production").allow_demo_auth
    for bad in ({"jwt_secret": config.DEFAULT_JWT_SECRET}, {"email_mode": "smtp"}, {"rate_limit": False}, {"mask_personal_data": False}, {"ai_daily_calls": 0}):
        with pytest.raises(RuntimeError):
            config.Settings(**{**good, **bad}).validate_security()


def test_the_list_names_real_endpoints_and_normal_runs_are_unchanged(client):
    real = {f"{m} {r.path}" for r in main.app.routes if isinstance(r, APIRoute) for m in r.methods}
    assert public_demo.ALLOWED - {"GET /"} <= real                                         # "/" needs the built web UI
    ada, sam = normal_auth(client, "ada"), normal_auth(client, "sam")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    assert client.get(f"/cases/{case}", headers=sam).status_code == 200
    assert "public_demo" not in client.get("/health").json()


def test_the_real_app_starts_closed():
    """In its own process, because the headers and API docs are set once at the start."""
    code = ("from app.main import app, SECURITY_HEADERS as h; print(app.docs_url, app.openapi_url, 'X-Frame-Options' in h, "
            "'https://huggingface.co' in h['Content-Security-Policy'])")
    import os
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "PUBLIC_DEMO": "1", "JWT_SECRET": SECRET})
    assert out.stdout.split() == ["None", "None", "False", "True"], out.stderr
