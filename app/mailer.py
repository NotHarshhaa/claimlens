"""Real email for evidence requests and reminders.

A person sees and can change every email before it goes. The draft is a fixed text with no AI in it, and it leaves out our
own reason for asking, because that can say what we suspect.

Mail servers have no idempotency keys, so a send that broke off after the text was handed over may or may not have
arrived. That is never retried automatically: a person is told, and decides.
"""
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formataddr, formatdate, parseaddr
from typing import Callable

from .config import settings
from .mocks import ExternalError
from .rules import _dt

MAILED = ("request_evidence", "notify_party")  # the actions that write to someone outside
TIMEOUT_S = 30
MAX_SUBJECT, MAX_BODY = 200, 10_000
_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")

WANTED = {
    "photo": "clear photos of the damage", "estimate": "the repair estimate", "invoice": "the repair invoice",
    "policy": "a copy of the policy record", "policy_wording": "the policy wording that applied on the date of the incident",
    "police_report": "a copy of the police report", "fire_report": "a copy of the fire report", "expert_report": "a copy of your report",
    "witness_statement": "a signed statement of what happened, with the date, time and place",
    "date_clarification": "confirmation of the date and time of the incident", "item_list": "a list of the items claimed for, with their values",
    "valuation": "a copy of the valuation",
}


class WillNotSend(ExternalError):
    """Trying again would give the same answer, so a person has to change something."""


class MaybeSent(WillNotSend):
    """The server had the whole email but never confirmed it."""


MAYBE = "the connection broke while the email was being sent, so it may have arrived. Check the sent mail before sending it again"


def live() -> bool:
    return settings.email_mode == "smtp"


def mode() -> str:
    """live: emails go out. test: they all go to EMAIL_TEST_TO. simulated: nothing goes out."""
    return "simulated" if not live() else "test" if settings.email_test_to else "live"


def is_address(value) -> bool:
    return isinstance(value, str) and len(value) <= 254 and bool(_ADDRESS.fullmatch(value))


def party_of(params: dict) -> str:
    """Who an action writes to, as the name their address is kept under."""
    return str(params.get("from") or params.get("to") or "claimant").strip().lower()[:60]


def clean(message: dict, need_address: bool) -> dict:
    """The message in the form that is stored and sent. Raises ValueError with what to correct."""
    if message.get("channel") == "other":
        note = (message.get("note") or "").strip()
        if len(note) < 3:
            raise ValueError("say how you asked, for example: police portal, reference 123")
        return {"channel": "other", "note": note[:500]}
    to, subject = (message.get("to") or "").strip(), (message.get("subject") or "").strip()
    body = (message.get("body") or "").replace("\r\n", "\n").strip()
    if to and not is_address(to):
        raise ValueError(f"{to[:80]} is not an email address")
    if need_address and not to:
        raise ValueError("add the email address to send it to")
    if not subject or not body:
        raise ValueError("the email needs a subject and a text")
    if len(subject) > MAX_SUBJECT or len(body) > MAX_BODY:
        raise ValueError(f"keep the subject under {MAX_SUBJECT} characters and the text under {MAX_BODY}")
    if any(ord(c) < 32 or ord(c) == 127 for c in subject):
        raise ValueError("the subject must be one line")
    return {"channel": "email", "to": to or None, "subject": subject, "body": body}


def _day(value) -> str | None:
    d = _dt(value)
    return f"{d.day} {d:%B %Y}" if d else None


def draft(st: dict, action_type: str, params: dict, user: dict) -> dict:
    """A first version of the email, for a person to check."""
    number = st["case"].get("claim_number")
    first = st["actions"].get(params.get("request")) if action_type == "notify_party" else None
    kind = str(params.get("kind") or params.get("about") or "")
    want = WANTED.get(kind) or (f"the {kind.replace('_', ' ')}" if kind else "the information described below")
    loss = _day(st["case"].get("loss_time"))
    claim = f"claim {number}" + (f", for an incident on {loss}" if loss else "")
    if first:
        asked = _day(first.get("updated_at"))
        subject = f"Reminder: claim {number}"
        opening = f"{f'On {asked} we' if asked else 'We'} asked you for {want}, for {claim}. We do not have it yet.\n\nIf you have already sent it, please ignore this email."
    else:
        subject = f"Claim {number}: request for {kind.replace('_', ' ') or 'information'}"
        opening = f"We are working on {claim}. To take it further, please send us {want}."
    name = user["name"].split(" (")[0] if user.get("kind") == "human" else None
    body = (f"Hello,\n\n{opening}\n\nPlease reply to this email, attach any files, and keep the claim number in the subject line. "
            f"If you do not have it, or need more time, reply and tell us.\n\nThank you,\n{f'{name}, ' if name else ''}Claims team")
    by_hand = bool(first and (first.get("message") or {}).get("channel") == "other")
    return {"channel": "other" if by_hand else "email", "to": st["contacts"].get(party_of(params)), "subject": subject[:MAX_SUBJECT], "body": body}


# ---------- sending ----------

def _tls() -> ssl.SSLContext:
    return ssl.create_default_context()


def _said(code, text) -> str:
    text = text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text)
    return f"{code} {' '.join(text.split())[:200]}"


def _refused(what: str, code: int, text) -> ExternalError:
    """4xx means "not now", 5xx means "no"."""
    return (WillNotSend if code >= 500 else ExternalError)(f"{what}: {_said(code, text)}")


def _open() -> smtplib.SMTP:
    host, port = settings.smtp_host, settings.smtp_port
    server = None
    try:
        if settings.smtp_security == "ssl":
            server = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_S, context=_tls())
        else:
            server = smtplib.SMTP(host, port, timeout=TIMEOUT_S)
            if settings.smtp_security == "starttls":  # required, never "if offered": the password must not go out in the clear
                server.starttls(context=_tls())
        server.ehlo_or_helo_if_needed()
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password)
        return server
    except smtplib.SMTPAuthenticationError as e:
        problem = _refused("the mail server did not accept the user name or password", e.smtp_code, e.smtp_error)
    except smtplib.SMTPNotSupportedError as e:
        problem = WillNotSend(f"the mail server cannot be used with these settings: {e}")
    except ssl.SSLCertVerificationError:
        problem = WillNotSend(f"the mail server {host} did not prove who it is (its certificate was not accepted)")
    except (OSError, smtplib.SMTPException) as e:
        problem = ExternalError(f"could not connect to the mail server {host}: {type(e).__name__}: {str(e)[:160]}")
    if server:
        server.close()
    raise problem


def probe() -> None:
    """Connect and sign in, and send nothing."""
    _open().close()


def build(message: dict, key: str, earlier: str | None = None) -> EmailMessage:
    name, sender = parseaddr(settings.email_from)
    to, subject, body = message["to"], message["subject"], message["body"]
    if settings.email_test_to:
        to, subject, body = settings.email_test_to, f"[TEST] {subject}", f"[Test: this email was meant for {to}]\n\n{body}"
    m = EmailMessage(policy=SMTP.clone(cte_type="7bit"))
    m["From"], m["To"], m["Subject"], m["Date"] = formataddr((name, sender)), to, subject, formatdate()
    m["Message-ID"] = f"<{key[:40]}@{sender.split('@')[1]}>"  # the same for every try, so a mailbox can spot a repeat
    if earlier:  # keeps a reminder in the same conversation as the request
        m["In-Reply-To"] = m["References"] = earlier
    m.set_content(body + "\n")
    return m


def send(message: dict, key: str, handing_over: Callable[[], None], earlier: str | None = None) -> dict:
    """Send one email and return what was sent. `handing_over` runs just before the text leaves us."""
    m = build(message, key, earlier)
    server = _open()
    try:
        try:
            code, said = server.mail(parseaddr(settings.email_from)[1])
            if code >= 400:
                raise _refused("the mail server did not accept the sender address", code, said)
            code, said = server.rcpt(m["To"])
            if code >= 400:
                raise _refused(f"the mail server did not accept the address {m['To']}", code, said)
        except (OSError, smtplib.SMTPException) as e:
            raise ExternalError(f"the mail server stopped answering: {type(e).__name__}") from e
        handing_over()
        try:
            code, said = server.data(m.as_bytes())
        except smtplib.SMTPDataError as e:  # refused before it took the text
            raise _refused("the mail server did not take the email", e.smtp_code, e.smtp_error) from e
        except (OSError, smtplib.SMTPException) as e:
            raise MaybeSent(MAYBE) from e
        if code != 250:
            raise _refused("the mail server did not take the email", code, said)
        try:
            server.quit()
        except (OSError, smtplib.SMTPException):
            pass  # it already accepted the email
    finally:
        server.close()
    return {"channel": "email", "to": m["To"], "message_id": m["Message-ID"], **({"meant_for": message["to"]} if settings.email_test_to else {})}
