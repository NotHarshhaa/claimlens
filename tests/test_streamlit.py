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
    assert not at.exception
    at.session_state["case_id"] = case
    pages = list(at.sidebar.radio[0].options)
    assert len(pages) == 8
    for page in pages:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, (page, [e.value for e in at.exception])
    at.sidebar.radio[0].set_value("Policy and search").run()
    assert any("Clause 2.1" in i.value for i in at.info)
    at.sidebar.radio[0].set_value("Hypotheses").run()
    assert {s.value for s in at.subheader} >= {"H1 As reported", "H2 Pre-existing damage", "H3 Repair scope overstated"}


def test_auditor_is_read_only(client):
    at = _app(client, "otto").run()
    assert not at.exception
    assert not [b for b in at.sidebar.button if b.label == "Load sample case"]
