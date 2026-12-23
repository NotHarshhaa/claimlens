"""The Streamlit dashboard renders every screen against the real API (in-process) without errors."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from tests.conftest import auth


def _app(client, user="ada"):
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "streamlit_app.py"), default_timeout=60)
    at.session_state["_client"] = client
    at.session_state["token"] = auth(client, user)["Authorization"].split()[1]
    at.session_state["user"] = user
    return at


def test_every_screen_renders(client):
    ada = auth(client, "ada")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    for n in ("police_report.pdf", "invoice_v1.pdf", "expert_report.pdf"):
        client.post(f"/cases/{case}/sample-evidence", json={"name": n}, headers=ada)
    at = _app(client).run()
    assert not at.exception, [e.value for e in at.exception]
    at.session_state["case_id"] = case
    at.run()
    assert [t.label for t in at.tabs] == ["Investigation", "Hypotheses", "Evidence", "Policy and search", "Approvals and audit", "Summary"]
    page = " ".join(m.value for m in at.markdown)
    assert "Clause 2.1" in page and "pre-existing damage" in page.lower()          # policy tab
    assert "H2 · Pre-existing damage" in page and "Strong support" in page          # hypotheses tab
    assert "Police report gives a different accident date" in page                  # investigation tab
    assert "Knowledge index (RAG)" in page and "chunks stored" in page and "local hashing model" in page
    assert "Hash chain intact" in page                                              # audit tab
    at.sidebar.radio[0].set_value("Work queue").run()
    assert not at.exception, [e.value for e in at.exception]
    [r for r in at.radio if r.label == "Whose work"][0].set_value("all").run()
    assert not at.exception, [e.value for e in at.exception]
    assert "CLM-2026-0142" in " ".join(m.value for m in at.markdown)


def test_a_request_is_checked_before_it_goes(client):
    case = client.post("/admin/load-sample", headers=auth(client, "ada")).json()["case_id"]
    at = _app(client)
    at.session_state["case_id"] = case
    at.run()
    before = client.get(f"/cases/{case}", headers=auth(client, "ada")).json()["actions"]
    next(b for b in at.button if b.label == "Write request").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert client.get(f"/cases/{case}", headers=auth(client, "ada")).json()["actions"] == before  # opening the draft sends nothing
    assert "Nothing will be sent" in " ".join(w.value for w in at.warning)
    next(t for t in at.text_input if t.label == "Email address").set_value("desk@police.test")
    next(t for t in at.text_area if t.label == "Text").set_value("Changed by Ada")
    at.button(key="send-email").click().run()
    assert not at.exception, [e.value for e in at.exception]
    after = client.get(f"/cases/{case}", headers=auth(client, "ada")).json()["actions"]
    new = next(a for k, a in after.items() if k not in before)
    assert new["message"]["body"] == "Changed by Ada" and new["message"]["to"] == "desk@police.test"


def test_a_summary_is_signed_and_downloaded(client):
    case = client.post("/admin/load-sample", headers=auth(client, "ada")).json()["case_id"]
    at = _app(client)
    at.session_state["case_id"] = case
    at.run()
    next(t for t in at.text_area if t.label == "Your view of the claim").set_value("Pay the rear repairs only.")
    next(b for b in at.button if b.label == "Sign as Ada").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert client.get(f"/cases/{case}/summary", headers=auth(client, "ada")).json()["signed"]["assessment"] == "Pay the rear repairs only."
    next(b for b in at.button if b.label == "Prepare signed PDF").click().run()
    assert not at.exception, [e.value for e in at.exception]
    v = client.get(f"/cases/{case}/summary", headers=auth(client, "ada")).json()
    assert at.session_state[f"pdf-{case}-{v['signature']}-1"].startswith(b"%PDF")


def test_auditor_is_read_only(client):
    at = _app(client, "otto").run()
    assert not at.exception
    assert not [b for b in at.sidebar.button if "Load sample case" in b.label]


def test_stale_api_is_reported_not_crashed(client):
    """A dashboard talking to an API from before its endpoints existed says so, instead of a 404 traceback."""
    class OldApi:
        def request(self, method, path, **kw):
            class R:
                status_code, headers = 200, {"content-type": "application/json"}
                json = staticmethod(lambda: {"ok": True})  # an old /health: no api_level
            return R()

    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "streamlit_app.py"), default_timeout=60)
    at.session_state["_client"] = OldApi()
    at.session_state["token"], at.session_state["user"] = "x", "ada"
    at.run()
    assert not at.exception
    assert "running older code than this dashboard" in " ".join(m.value for m in at.markdown)


def test_every_problem_claim_loads_from_the_sidebar(client):
    from app.problem_claims import CLAIMS

    at = _app(client).run()
    for name, c in CLAIMS.items():
        at.button(key=f"problem-{name}").click().run()
        assert not at.exception, name
        assert f'>{c["fnol"]["claim_number"]}' in " ".join(m.value for m in at.main.markdown), name


def test_a_claim_that_does_not_load_is_reported_not_crashed(client):
    """A slow or broken load shows a message and the dashboard stays usable."""
    import httpx

    class Slow:
        def request(self, method, path, **kw):
            if path.startswith("/admin/load-sample"):
                raise httpx.ReadTimeout("timed out")
            return client.request(method, path, **kw)

    at = _app(client)
    at.session_state["_client"] = Slow()
    at.run()
    at.button(key="problem-mismatches").click().run()
    assert not at.exception
    assert "did not load" in " ".join(x.value for x in at.toast)
