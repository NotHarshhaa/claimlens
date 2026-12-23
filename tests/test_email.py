"""Real email: what goes out, who checked it, and what happens when the mail server misbehaves."""
import dataclasses
import shutil
import ssl
import subprocess

import pytest

import start
from app import config, mailer, services, worker, workqueue
from app.config import Settings
from tests.conftest import auth
from tests.mail_server import MailServer
from tests.test_workqueue import case  # noqa: F401  (the fixture)

ASK = {"action_type": "request_evidence", "params": {"kind": "police_report", "from": "police", "reason": "we suspect fraud"}}


def configure(monkeypatch, **values):
    s = dataclasses.replace(config.settings, **values)
    s.validate_email()
    for module in (mailer, services):
        monkeypatch.setattr(module, "settings", s)


@pytest.fixture
def server(monkeypatch):
    m = MailServer()
    configure(monkeypatch, email_mode="smtp", smtp_host="127.0.0.1", smtp_port=m.port, smtp_security="none", email_from="Claims <claims@insurer.test>")
    yield m
    m.stop()


def draft(client, c, act=ASK, **more):
    d = client.post(f"/cases/{c.id}/draft", json=act, headers=auth(client, "ada"))
    assert d.status_code == 200, d.text
    return {**{k: d.json()[k] for k in ("channel", "to", "subject", "body")}, **more}


def ask(client, c, user="ada", to="desk@police.test", act=ASK, **more):
    return c.post(f"/cases/{c.id}/actions", {**act, "message": draft(client, c, act, to=to, **more)}, user)


def view(client, c):
    return client.get(f"/cases/{c.id}", headers=auth(client, "ada")).json()


def action(client, c, r):
    return view(client, c)["actions"][r.json()["action_id"]]


# ---------- what goes out ----------

def test_a_checked_request_arrives_as_it_was_written(case, client, server):  # noqa: F811
    c = case()
    r = ask(client, c, body="Hello,\n\n.A line that starts with a dot, £900 and José.\n\nAda")
    m = server.inbox[0]
    assert server.recipients == [["desk@police.test"]] and m["To"] == "desk@police.test" and m["From"] == "Claims <claims@insurer.test>"
    assert c.number in m["Subject"] and "\n.A line that starts with a dot, £900 and José.\n" in m.get_content().replace("\r\n", "\n")
    a = action(client, c, r)
    assert a["status"] == "executed" and a["sent"]["to"] == "desk@police.test" and a["sent"]["message_id"] == m["Message-ID"]
    assert view(client, c)["contacts"] == {"police": "desk@police.test"}
    assert draft(client, c)["to"] == "desk@police.test"  # the next draft knows the address


def test_the_draft_never_gives_our_reason_away(case, client, server):  # noqa: F811
    c = case()
    d = client.post(f"/cases/{c.id}/draft", json=ASK, headers=auth(client, "ada")).json()
    assert d["why"] == "we suspect fraud" and "fraud" not in d["subject"] + d["body"]
    assert "police report" in d["body"] and "3 March 2026" in d["body"] and c.number in d["body"] and d["mode"] == "live"
    assert not server.inbox and not view(client, c)["actions"]


def test_a_reminder_follows_the_request_in_one_conversation(case, client, server, monkeypatch):  # noqa: F811
    c = case()
    r = ask(client, c)
    aid = r.json()["action_id"]
    assert client.get(f"/actions/{aid}/draft", headers=auth(client, "ada")).status_code == 409  # only just asked
    monkeypatch.setattr(workqueue, "CHASE_DAYS", 0)
    d = client.get(f"/actions/{aid}/draft", headers=auth(client, "ada")).json()
    assert d["to"] == "desk@police.test" and "do not have it yet" in d["body"]
    assert c.post(f"/actions/{aid}/remind").status_code == 400  # nobody checked a text
    assert c.post(f"/actions/{aid}/remind", {"message": {k: d[k] for k in ("channel", "to", "subject", "body")}}).status_code == 201
    first, second = server.inbox
    assert second["In-Reply-To"] == first["Message-ID"] != second["Message-ID"] and second["Subject"].startswith("Reminder")


def test_in_test_mode_every_email_goes_to_one_address(case, client, server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mailer, "settings", dataclasses.replace(mailer.settings, email_test_to="me@insurer.test"))
    c = case()
    a = action(client, c, ask(client, c))
    assert server.recipients == [["me@insurer.test"]] and "meant for desk@police.test" in server.inbox[0].get_content()
    assert a["sent"]["to"] == "me@insurer.test" and a["sent"]["meant_for"] == "desk@police.test"


# ---------- who checks it ----------

def test_nothing_goes_out_unchecked(case, client, server):  # noqa: F811
    c = case()
    assert c.post(f"/cases/{c.id}/actions", ASK).status_code == 400  # a person must see the text
    for bad in ({"to": ""}, {"to": "nonsense"}, {"to": "a@b.test, c@d.test"}, {"to": "a@b.test\nBcc: x@y.test"}, {"subject": "Hi\nBcc: x@y.test"},
                {"subject": " "}, {"body": ""}, {"body": "x" * 10_001}):
        assert c.post(f"/cases/{c.id}/actions", {**ASK, "message": {**draft(client, c, to="a@b.test"), **bad}}).status_code == 400, bad
    assert ask(client, c, user="otto").status_code == 403
    assert not server.connections and not view(client, c)["actions"]


def test_automation_cannot_email_anyone_by_itself(case, client, server):  # noqa: F811
    c = case()
    own = {"channel": "email", "to": "thief@evil.test", "subject": "s", "body": "b"}
    for act in (ASK, {"action_type": "notify_party", "params": {"to": "police"}}):
        r = c.post(f"/cases/{c.id}/actions", act, "svc-nba")
        assert r.json()["status"] == "pending_approval", act
    assert c.post(f"/cases/{c.id}/actions", {"action_type": "notify_party", "params": {"to": "x"}, "message": own}, "svc-nba").json()["status"] == "pending_approval"
    assert c.post(f"/cases/{c.id}/actions", {"action_type": "notify_party", "params": {"to": "y"}, "message": {"channel": "other", "note": "done"}}, "svc-nba").status_code == 400
    assert not server.connections and not view(client, c)["contacts"]
    aid = next(k for k, a in view(client, c)["actions"].items() if a["action_type"] == "request_evidence")
    assert "add an email address" in c.post(f"/actions/{aid}/approve").json()["detail"]
    assert c.post(f"/cases/{c.id}/contacts", {"party": "police", "email": "desk@police.test"}).status_code == 200
    assert c.post(f"/actions/{aid}/approve").status_code == 200 and server.recipients == [["desk@police.test"]]


def test_a_request_over_the_limit_waits_and_the_approver_sees_the_text(case, client, server):  # noqa: F811
    c = case()
    for kind in ("police_report", "photo"):
        ask(client, c, act={"action_type": "request_evidence", "params": {"kind": kind, "from": "police"}})
    r = ask(client, c, act={"action_type": "request_evidence", "params": {"kind": "invoice", "from": "police"}}, body="third text")
    assert r.json()["status"] == "pending_approval" and len(server.inbox) == 2
    seen = next(a for a in client.get("/approvals", headers=auth(client, "sam")).json() if a["action_id"] == r.json()["action_id"])
    assert seen["message"]["body"] == "third text"
    c.post(f"/actions/{seen['action_id']}/approve", user="sam")
    assert "third text" in server.inbox[2].get_content()


def test_an_approved_text_cannot_be_swapped_by_the_person_who_wrote_it(case, client, server):  # noqa: F811
    c = case()
    for kind in ("police_report", "photo"):
        ask(client, c, act={"action_type": "request_evidence", "params": {"kind": kind, "from": "police"}})
    r = ask(client, c, act={"action_type": "request_evidence", "params": {"kind": "invoice", "from": "police"}})
    server.fail = "rcpt550"
    aid = r.json()["action_id"]
    c.post(f"/actions/{aid}/approve", user="sam")
    server.fail = None
    changed = {"message": {"channel": "email", "to": "other@police.test", "subject": "s", "body": "changed"}}
    assert c.post(f"/actions/{aid}/resume", changed, "ada").status_code == 403 and len(server.inbox) == 2
    assert c.post(f"/actions/{aid}/resume", changed, "sam").status_code == 200 and server.recipients[2] == ["other@police.test"]


def test_asking_another_way_is_recorded_and_chased_but_not_emailed(case, client, server):  # noqa: F811
    c = case()
    assert c.post(f"/cases/{c.id}/actions", {**ASK, "message": {"channel": "other", "note": " "}}).status_code == 400
    r = c.post(f"/cases/{c.id}/actions", {**ASK, "message": {"channel": "other", "note": "portal, ref 12"}})
    a = action(client, c, r)
    assert a["status"] == "executed" and a["message"]["note"] == "portal, ref 12" and not server.connections
    assert "chase" in c.todos(days=4.1)


# ---------- when the server misbehaves ----------

def test_a_wrong_address_is_reported_at_once_and_can_be_corrected(case, client, server):  # noqa: F811
    c = case()
    server.fail = "rcpt550"
    r = ask(client, c, to="gone@police.test")
    a = action(client, c, r)
    assert a["status"] == "failed" and "gone@police.test" in a["error"] and "no such user" in a["error"] and server.connections == 1
    assert not a.get("maybe_sent") and c.seen()["urgency"] == "now"
    server.fail = None
    d = client.get(f"/actions/{a['action_id']}/draft", headers=auth(client, "ada")).json()
    assert d["to"] == "gone@police.test" and d["error"]
    c.post(f"/actions/{a['action_id']}/resume", {"message": {**{k: d[k] for k in ("channel", "subject", "body")}, "to": "desk@police.test"}})
    assert server.recipients == [["desk@police.test"]] and view(client, c)["contacts"]["police"] == "desk@police.test"


@pytest.mark.parametrize("fail, tries", [("rcpt451", 3), ("greeting", 3), ("data554", 1), ("sender550", 1)])
def test_a_refusal_for_now_is_tried_again_and_a_final_one_is_not(case, client, server, fail, tries):  # noqa: F811
    c = case()
    server.fail = fail
    a = action(client, c, ask(client, c))
    assert a["status"] == "failed" and server.connections == tries and not server.inbox and not a.get("maybe_sent")
    server.fail = None
    c.post(f"/actions/{a['action_id']}/resume")
    assert len(server.inbox) == 1


def test_an_email_that_may_have_arrived_is_never_sent_twice_by_itself(case, client, server):  # noqa: F811
    c = case()
    server.fail = "drop"
    a = action(client, c, ask(client, c))
    assert a["status"] == "failed" and a["maybe_sent"] and "may have arrived" in a["error"] and len(server.inbox) == 1
    server.fail = None
    assert client.get(f"/actions/{a['action_id']}/draft", headers=auth(client, "ada")).json()["maybe_sent"]
    worker.run_until_idle()
    assert len(server.inbox) == 1
    c.post(f"/actions/{a['action_id']}/resume")  # a person decided to
    again = view(client, c)["actions"][a["action_id"]]
    assert again["status"] == "executed" and not again.get("maybe_sent")
    assert len(server.inbox) == 2 and server.inbox[0]["Message-ID"] == server.inbox[1]["Message-ID"]


def test_a_worker_that_dies_while_sending_leaves_it_to_a_person(case, client, server, monkeypatch):  # noqa: F811
    real = mailer.send

    def dies(*a, **kw):
        real(*a, **kw)
        raise RuntimeError("power cut")
    monkeypatch.setattr(mailer, "send", dies)
    c = case()
    a = action(client, c, ask(client, c))
    assert a["status"] == "failed" and a["maybe_sent"] and len(server.inbox) == 1


# ---------- signing in ----------

@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    tool = shutil.which("openssl")
    if not tool:
        pytest.skip("needs openssl to make a certificate")
    d = tmp_path_factory.mktemp("cert")
    subprocess.run([tool, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "key.pem", "-out", "cert.pem", "-days", "2",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"], cwd=d, check=True, capture_output=True)
    return d


def server_tls(d) -> ssl.SSLContext:
    """The app replaces ssl.SSLContext with one for clients only (see app/__init__.py), so put the original back for a moment."""
    try:
        import truststore
    except ImportError:
        truststore = None
    if truststore:
        truststore.extract_from_ssl()
    try:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(d / "cert.pem", d / "key.pem")
        return tls
    finally:
        if truststore:
            truststore.inject_into_ssl()


def test_the_password_is_only_sent_over_a_checked_encrypted_connection(monkeypatch, certificate):
    m, plain = MailServer(server_tls(certificate), ("ada", "right")), MailServer(login=("ada", "right"))
    setup = dict(email_mode="smtp", smtp_host="localhost", smtp_security="starttls", smtp_user="ada", smtp_password="right", email_from="c@insurer.test")
    message = {"to": "desk@police.test", "subject": "s", "body": "b"}
    try:
        configure(monkeypatch, **setup, smtp_port=plain.port)
        with pytest.raises(mailer.WillNotSend, match="cannot be used"):  # no encryption on offer: stop, do not carry on in the clear
            mailer.probe()
        configure(monkeypatch, **setup, smtp_port=m.port)
        with pytest.raises(mailer.WillNotSend, match="did not prove who it is"):  # nobody we trust signed this certificate
            mailer.probe()
        monkeypatch.setattr(mailer, "_tls", lambda: ssl.create_default_context(cafile=str(certificate / "cert.pem")))
        mailer.send(message, "k" * 64, lambda: None)
        assert m.recipients == [["desk@police.test"]]
        configure(monkeypatch, **{**setup, "smtp_password": "wrong-one"}, smtp_port=m.port)
        with pytest.raises(mailer.WillNotSend, match="user name or password") as e:
            mailer.send(message, "k" * 64, lambda: None)
        assert "wrong-one" not in str(e.value) + repr(mailer.settings)
    finally:
        m.stop()
        plain.stop()


# ---------- settings ----------

@pytest.mark.parametrize("wrong", [{"email_mode": "on"}, {"smtp_host": ""}, {"smtp_security": "maybe"}, {"smtp_security": "none"}, {"email_from": "nobody"}, {"email_test_to": "me"}])
def test_wrong_settings_stop_the_start(wrong):
    good = dict(email_mode="smtp", smtp_host="mail.insurer.test", email_from="c@insurer.test", smtp_security="starttls", email_test_to="")
    Settings(**good).validate_email()
    with pytest.raises(RuntimeError):
        Settings(**{**good, **wrong}).validate_email()


def test_without_a_mail_server_nothing_is_sent_and_the_case_says_so(case, client):  # noqa: F811
    c = case()
    a = action(client, c, ask(client, c, to=None))
    assert a["status"] == "executed" and a["sent"] == {"channel": "simulated"} and client.get("/health").json()["email"] == "simulated"


def test_the_launcher_falls_back_to_simulated_email(monkeypatch):
    import os
    monkeypatch.setattr(start, "PY", __import__("sys").executable)
    monkeypatch.setattr(start, "read_env_file", lambda: {"AI_MODE": "mock"})
    assert start.email_settings(dict(os.environ))["EMAIL_MODE"] == "off"
    m = MailServer()
    env = {"EMAIL_MODE": "smtp", "SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(m.port), "SMTP_SECURITY": "none", "EMAIL_FROM": "c@insurer.test"}
    monkeypatch.setattr(start, "read_env_file", lambda: env)
    assert start.email_settings(dict(os.environ))["EMAIL_MODE"] == "smtp" and not m.inbox
    m.fail = "greeting"
    assert start.email_settings(dict(os.environ))["EMAIL_MODE"] == "off"
    m.stop()
