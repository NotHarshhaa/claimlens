"""Streamlit investigation dashboard for ClaimLens. A thin client: every fact, rule and approval lives in the API.

Run:  streamlit run streamlit_app.py        (API_URL defaults to http://127.0.0.1:8000)
"""
import html
import os
import re
from datetime import datetime

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")  # not "localhost": on Windows that waits 2 s per call
TIMEOUT = 180  # seconds: the first load of a claim waits for live AI answers
NEEDS_API_LEVEL = 6  # the dashboard uses endpoints added up to this level
USERS = {"ada": ("Ada", "Claims handler"), "sam": ("Sam", "Senior adjuster"), "sia": ("Sia", "SIU investigator"),
         "otto": ("Otto", "Auditor, read-only")}
LEVEL = {"strong_support": ("Strong support", "ok"), "some_support": ("Some support", "info"),
         "contested": ("Contested", "warn"), "contradicted": ("Contradicted", "bad"), "untested": ("Untested", "muted")}
EPI = {"RECORDED_FACT": ("F", "Fact", "#0a1217"), "AI_INFERENCE": ("I", "Inference", "#9a6700"),
       "USER_INPUT": ("U", "User input", "#5b4678"), "AUTOMATED_ACTION": ("A", "Automated", "#24476b"),
       "HUMAN_DECISION": ("H", "Human decision", "#cdfe00;color:#0a1217;box-shadow:0 0 0 1px #0a1217")}
LATE = [("police_report.pdf", "Police report"), ("invoice_v1.pdf", "Invoice"), ("expert_report.pdf", "Expert report"),
        ("dashcam.mp4", "Dashcam video"), ("dashcam_meta.json", "Dashcam metadata"), ("estimate_v2.json", "Revised estimate")]
FILE_ID = re.compile(r"evv_\w+")
TABS = ["Investigation", "Hypotheses", "Evidence", "Policy and search", "Approvals and audit", "Summary"]

st.set_page_config(page_title="ClaimLens — Enterprise AI-Powered Insurance Claims Intelligence Platform", page_icon="🔎", layout="wide", initial_sidebar_state="expanded")

st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@100..900&family=Geist+Mono:wght@400..700&display=swap');
/* Tokens come from DESIGN.md, as in web/src/index.css. Lime marks what a person needs to look at or do. */
:root{--ink:#0a1217;--gray:#f1f1f1;--line:#e6e7e8;--muted:#54595d;--lime:#cdfe00;--blueprint:#dceaf8;--material:#f4e3cd;--site:#ddefe2;
--draft:#3e4a50;--input:#9a6700;--done:#1a7f55;--plan:#24476b;--soft:rgba(255,255,255,.75);
--sans:"Aspekta","Inter","Segoe UI",system-ui,sans-serif;--mono:"Geist Mono",ui-monospace,Menlo,Consolas,monospace}
#MainMenu,footer,[data-testid="stToolbar"],[data-testid="stDecoration"],.stDeployButton{display:none!important}
header[data-testid="stHeader"]{background:transparent}
.block-container{padding-top:1.4rem;padding-bottom:3rem;max-width:1400px}
.stApp,[data-testid="stAppViewContainer"],[data-testid="stMain"]{background:#fff!important;color:var(--ink)!important}
html,body,.stApp,.stMarkdown,.stMarkdown p,.stButton button,.stTabs button,label,input,textarea,h1,h2,h3,h4,h5,[data-testid="stCaptionContainer"]{font-family:var(--sans)}
[data-testid="stIconMaterial"],.material-symbols-rounded,.material-icons{font-family:"Material Symbols Rounded","Material Icons"!important}
[data-testid="stMain"] .stMarkdown :is(h1,h2,h3,h4,h5){color:var(--ink);font-weight:550;letter-spacing:-.4px}
[data-testid="stMain"] .stMarkdown h4{font-size:24px;letter-spacing:-.24px}
[data-testid="stCaptionContainer"],[data-testid="stCaptionContainer"] p{color:var(--muted)!important}
.muted{color:var(--muted);font-size:14px}.small{font-size:13px}
.empty{color:var(--muted);font-size:14px;padding:6px 0}
/* buttons */
.stButton button,[data-testid="stPopover"] button{border-radius:999px;font-weight:500}
.stButton button p{color:inherit!important}
.stButton button[kind="primary"]{background:var(--lime)!important;border:1px solid var(--lime)!important;color:var(--ink)!important;font-weight:550}
.stButton button[kind="primary"]:hover{background:var(--ink)!important;border-color:var(--ink)!important;color:var(--lime)!important}
[data-testid="stMain"] .stButton button[kind="secondary"]{background:#fff!important;border:1px solid var(--line)!important;color:var(--ink)!important}
[data-testid="stMain"] .stButton button[kind="secondary"]:hover{border-color:var(--ink)!important}
/* sidebar */
section[data-testid="stSidebar"]{background:var(--ink);border-right:0}
section[data-testid="stSidebar"] :is(p,span,label,b,div){color:#fff}
section[data-testid="stSidebar"] hr{border-color:rgba(255,255,255,.2)}
section[data-testid="stSidebar"] [data-testid="stSelectbox"] :is([role="group"],[data-baseweb="select"] div,input,button){background-color:#0a1217!important;color:#fff!important;-webkit-text-fill-color:#fff!important;opacity:1!important}
section[data-testid="stSidebar"] [data-testid="stSelectbox"] [role="group"]{border-color:rgba(255,255,255,.35)!important}
section[data-testid="stSidebar"] [data-testid="stSelectbox"] svg{fill:#fff!important}
section[data-testid="stSidebar"] .stButton button{padding-left:6px;padding-right:6px}
section[data-testid="stSidebar"] .stButton button[kind="secondary"]{background:transparent!important;border:1px solid rgba(255,255,255,.35)!important;color:#fff!important}
section[data-testid="stSidebar"] .stButton button[kind="secondary"]:hover{background:#fff!important;color:var(--ink)!important}
section[data-testid="stSidebar"] .stButton button[kind="primary"]:hover{background:#fff!important;border-color:#fff!important;color:var(--ink)!important}
section[data-testid="stSidebar"] .stButton button[kind="primary"] :is(p,span,div){color:var(--ink)!important}
section[data-testid="stSidebar"] .stButton button[kind="secondary"]:hover :is(p,span,div){color:var(--ink)!important}
section[data-testid="stSidebar"] [role="radiogroup"] label{padding:6px 12px;border-radius:999px}
section[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){background:rgba(255,255,255,.14)}
.brand{display:flex;align-items:center;gap:10px;font-size:22px;font-weight:600;letter-spacing:-.4px;margin:2px 0 4px}
.brand i{width:20px;height:20px;border-radius:50%;border:2px solid #fff;background:var(--lime);box-shadow:inset 0 0 0 3px var(--ink);display:inline-block}
.tag{font-size:13px;color:var(--soft)!important;line-height:1.45;margin-bottom:14px}
.who{border-top:1px solid rgba(255,255,255,.2);padding:10px 0 4px;margin:8px 0 4px}
.who b{display:block;font-size:20px;font-weight:550;letter-spacing:-.4px}.who span{font-size:13px;color:var(--soft)!important}
/* badges */
.pill{display:inline-block;font-size:12px;font-weight:500;border-radius:999px;padding:2px 10px;margin-right:6px;color:#fff;background:var(--draft)}
.pill.ok{background:var(--done)}.pill.info{background:var(--plan)}.pill.warn{background:var(--input)}.pill.bad{background:var(--ink);color:var(--lime)}
.chip{display:inline-block;font-family:var(--mono);font-size:12px;letter-spacing:-.36px;background:var(--gray);border-radius:4px;padding:1px 7px;margin:4px 4px 2px 0;color:var(--ink)}
.epi{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:500;margin-right:8px}
.epi b{display:inline-block;width:17px;height:17px;border-radius:4px;color:#fff;font-size:10px;text-align:center;line-height:17px}
.score{font-family:var(--mono);font-size:12px;color:var(--muted)}
.rank{font-weight:650;font-size:28px;line-height:1;letter-spacing:-1px;margin-right:14px;vertical-align:-3px}
/* cards */
.card,.hit{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:8px;color:var(--ink)}
.card h4{margin:0 0 4px;font-size:16px!important;font-weight:550;letter-spacing:-.1px!important;padding:0}
.card.sev-high,.card.sev-medium,.card.sev-low{background:var(--material);border-color:var(--material)}
.card[class*="sev-"] .chip{background:#fff}
.hyp{border-radius:24px;padding:24px;height:100%;margin-bottom:8px;color:var(--ink);background:var(--blueprint)}
[data-testid="stColumn"]:nth-child(2) .hyp{background:var(--material)}[data-testid="stColumn"]:nth-child(3) .hyp{background:var(--site)}
.hyp h3{margin:12px 0 4px;font-size:24px!important;line-height:1.2;padding:0}.hyp.bad h3{text-decoration:line-through;text-decoration-thickness:2px}
.bar{display:flex;height:14px;border-radius:4px;overflow:hidden;border:1.5px solid var(--ink);margin:14px 0 6px}
.bar i{display:block}.bar .f{background:var(--ink)}.bar .a{background:repeating-linear-gradient(45deg,var(--ink) 0 1.5px,transparent 1.5px 6px)}
.q{font-size:13px;margin:5px 0}
table.mx{width:100%;border-collapse:collapse;font-size:13px;color:var(--ink)}
table.mx th{text-align:left;padding:9px 12px;font-weight:550;border:0;border-bottom:1px solid var(--ink)}
table.mx td{padding:9px 12px;border:0;border-bottom:1px solid var(--line);vertical-align:top}
table.mx .sup{background:var(--site)}table.mx .wk{background:var(--material)}
.clause{background:var(--site);border-radius:12px;padding:14px 18px;margin-bottom:8px;color:var(--ink)}
.clause .ref,.hit .ref{font-size:14px;font-weight:550}.clause p{margin:4px 0 0;font-size:15px}
.banner{border-radius:12px;padding:10px 18px;margin:0 0 12px;font-size:14px;color:var(--ink);background:var(--gray)}
.banner.bad{background:var(--lime)}.banner.ok{background:var(--site)}
[data-testid="stExpander"] details{border-radius:12px;border-color:var(--line)}
section[data-testid="stSidebar"] [data-testid="stExpander"] summary,section[data-testid="stSidebar"] [data-testid="stExpander"] summary:is(:hover,:focus,:active){background:transparent!important;color:#fff!important}
.demo-strip{background:var(--gray);border-radius:12px;padding:10px 18px;margin:2px 0 10px;font-size:14px;color:var(--ink)}
/* tabs: a dark pill bar */
.stTabs [role="tablist"]{gap:4px;background:var(--ink);border-radius:22.4px;padding:5px}
.stTabs [role="tab"]{flex:1;justify-content:center;height:36px;border-radius:22.4px;padding:8px 14px;color:var(--soft)}
.stTabs [role="tab"] p{font-size:12px;font-weight:500;letter-spacing:.88px;text-transform:uppercase;color:inherit}
.stTabs [role="tab"][aria-selected="true"]{background:#fff;color:var(--ink)}
.stTabs .react-aria-SelectionIndicator,.stTabs [data-baseweb="tab-highlight"],.stTabs [data-baseweb="tab-border"]{display:none}
/* sign-in */
.eyebrow{font-size:14px;color:var(--soft)!important;margin:0}.eyebrow::first-letter{text-transform:uppercase}
.login{background:var(--ink);border-radius:35.2px;padding:44px 48px;color:#fff;margin-bottom:22px;border-right:26px solid var(--lime)}
.login h1{font-size:68px;font-weight:650;line-height:.98;letter-spacing:-2.4px;text-transform:uppercase;margin:44px 0 18px;padding:0;color:#fff!important;max-width:900px}
.login h1 em{font-style:normal;color:var(--lime)}
.login p.lead{font-size:16px;color:var(--soft)!important;max-width:620px;line-height:1.5;margin:0}
.persona{background:var(--gray);border-radius:8px;padding:20px;min-height:190px;margin-bottom:8px;color:var(--ink)}
.persona b{font-size:24px;font-weight:550;letter-spacing:-.24px;display:block;line-height:1.2}.persona .role{font-size:15px;font-weight:550}
.persona p{font-size:13px;color:var(--muted);margin:12px 0 0;line-height:1.45}
/* case hero */
.hero{background:var(--ink);border-radius:35.2px;padding:28px 32px;color:#fff;display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;margin-bottom:12px}
.case-title{color:#fff;font-size:46px;font-weight:650;line-height:.98;letter-spacing:-1.96px;margin:8px 0 12px}
.hero .meta{color:var(--soft);font-size:15px}
.hero .chips{margin-top:12px}.hero .chips span{display:inline-block;border:1px solid rgba(255,255,255,.35);border-radius:999px;padding:3px 12px;font-size:12px;margin-right:6px;color:#fff}
.tiles{display:flex;flex-wrap:wrap}
.tile{padding:0 14px;border-left:1px solid var(--line);white-space:nowrap}
.tile b{font-size:44px;font-weight:650;line-height:1;letter-spacing:-1.96px;display:block}.tile span{font-size:12px;color:var(--muted)}
.hero .tile{border-color:rgba(255,255,255,.2)}.hero .tile b{color:#fff}.hero .tile span{color:var(--soft)}
.hero .tile.warn b{color:var(--lime)}
/* journey */
.journey{display:flex;flex-wrap:wrap;gap:4px;margin:0 0 16px;background:var(--gray);border-radius:12px;padding:10px 14px}
.jstep{flex:1 1 auto;display:flex;align-items:center;gap:6px;color:var(--muted);font-size:12px;white-space:nowrap}
.jstep.done{color:var(--ink)}.jstep.now{color:var(--ink);font-weight:600}
.jstep i{font-style:normal;display:inline-flex;width:19px;height:19px;border-radius:50%;align-items:center;justify-content:center;font-size:10px;font-weight:700;border:1px solid var(--muted);flex-shrink:0}
.jstep.done i{background:var(--ink);border-color:var(--ink);color:#fff}.jstep.now i{background:var(--lime);border-color:var(--ink)}
/* event map: the timeline as a drawn plan */
.metro{display:flex;overflow-x:auto;padding:22px 8px 20px;margin:2px 0 14px;background:#fff;border:14px solid var(--blueprint);border-radius:24px}
.stop{min-width:104px;flex:1;position:relative;padding-top:38px;text-align:center;color:var(--ink)}
.stop:before{content:"";position:absolute;top:14px;left:0;right:0;height:2px;background:var(--ink)}
.stop:first-child:before{left:50%}.stop:last-child:before{right:50%}
.stop .dot{position:absolute;top:8px;left:calc(50% - 7px);width:14px;height:14px;border-radius:50%;background:#fff;border:2px solid var(--ink);z-index:1}
.stop.conflict .dot,.stop.loss .dot{width:20px;height:20px;top:5px;left:calc(50% - 10px)}
.stop.conflict .dot{background:var(--lime)}.stop.loss .dot{background:var(--ink)}
.stop.stale{opacity:.55}
.stop time{font-family:var(--mono);font-size:11.5px;letter-spacing:-.36px;color:var(--muted);display:block}.stop .what{font-weight:600;font-size:13px;line-height:1.3;padding:0 6px}
.stop .delta{display:inline-block;margin-top:4px;font-size:12px;color:var(--muted)}
.stop.conflict .delta{background:var(--ink);color:var(--lime);font-weight:600;border-radius:999px;padding:1px 10px}
.stop.loss .what{display:inline-block;background:var(--lime);border-radius:4px;padding:1px 8px}
.stop .chip{margin:3px 0 0;font-size:11px;padding:1px 4px}
.mapcap{font-size:13px;color:var(--muted);margin:-4px 0 14px}
@media (max-width:760px){.login{padding:28px 24px;border-right-width:12px}.login h1,.case-title{font-size:38px;letter-spacing:-1.2px}.hero{padding:24px 20px;border-radius:24px}.tile b{font-size:38px}}
</style>""", unsafe_allow_html=True)


def who(v):
    """The policy team's internal code in words staff use. Anything else is unchanged."""
    return "policy team" if v == "policy_admin" else v


def esc(v) -> str:
    return html.escape(str(v))


def pill(text: str, tone: str = "muted") -> str:
    return f'<span class="pill {tone}">{esc(text)}</span>'


def chip(text: str) -> str:
    return f'<span class="chip">{esc(text)}</span>'


def epi(kind: str) -> str:
    letter, label, color = EPI[kind]
    return f'<span class="epi"><b style="background:{color}">{letter}</b>{label}</span>'


def show(markup: str) -> None:
    st.markdown(" ".join(markup.split("\n")), unsafe_allow_html=True)


def api(method: str, path: str, **kw):
    """One call to the API as the signed-in user. Errors are shown, never swallowed."""
    client = st.session_state.get("_client") or httpx.Client(base_url=API_URL, timeout=TIMEOUT)
    headers = {"Authorization": f"Bearer {st.session_state['token']}"} if st.session_state.get("token") else {}
    r = client.request(method, path, headers=headers, **kw)
    if r.status_code >= 400:
        detail = r.json().get("detail", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text
        raise RuntimeError(f"{r.status_code}: {detail}")
    return r.json()


def raw(path: str) -> bytes:
    """A file the API makes."""
    client = st.session_state.get("_client") or httpx.Client(base_url=API_URL, timeout=TIMEOUT)
    r = client.request("GET", path, headers={"Authorization": f"Bearer {st.session_state['token']}"})
    r.raise_for_status()
    return r.content


def sign_in(user_id: str) -> None:
    client = st.session_state.get("_client") or httpx.Client(base_url=API_URL, timeout=TIMEOUT)
    st.session_state.token = client.post("/auth/token", json={"user_id": user_id}).json()["access_token"]
    st.session_state.user = user_id


def flash(msg: str) -> None:
    st.session_state["_flash"] = msg


def do(method: str, path: str, ok: str, **kw) -> None:
    """Call the API, let the worker run, then show what happened on the next draw."""
    try:
        res = api(method, path, **kw)
        api("POST", "/admin/run-worker")
        flash(ok(res) if callable(ok) else ok)
    except RuntimeError as e:
        flash(f"⚠️ {e}")
    st.rerun()


MAILED = ("request_evidence", "notify_party")  # these write to someone outside, so a person checks the text first


@st.dialog("Check the email", width="large")
def compose(draft: dict, path: str, body: dict, ok) -> None:
    """Show the draft, let the person change it, then send it with the action."""
    st.markdown(f"**To {esc(who(draft['party'])).replace('_', ' ')}**")
    if draft["mode"] == "simulated":
        st.warning("Email is not set up, so this is only recorded. Nothing will be sent.")
    elif draft["mode"] == "test":
        st.warning(f"Test mode: this goes to {draft['test_to']}, not to the address below.")
    if draft.get("error"):
        st.error(("Careful: " if draft.get("maybe_sent") else "It was not sent: ") + draft["error"])
    if draft.get("why"):
        st.caption(f"Our reason, which is not in the email: {draft['why']}")
    how = st.radio("How to ask", ["email", "other"], index=int(draft["channel"] == "other"), horizontal=True,
                   format_func={"email": "Email", "other": "I asked another way"}.get)
    if how == "other":
        message = {"channel": "other", "note": st.text_input("How you asked", draft.get("note") or "", placeholder="Police portal, reference 123")}
    else:
        message = {"channel": "email", "to": st.text_input("Email address", draft.get("to") or ""),
                   "subject": st.text_input("Subject", draft["subject"]), "body": st.text_area("Text", draft["body"], height=280)}
    if st.button("Record it" if how == "other" or draft["mode"] == "simulated" else "Send email", type="primary", key="send-email"):
        try:
            res = api("POST", path, json={**body, "message": message})
        except RuntimeError as e:  # stay open, so nothing typed is lost
            st.error(str(e))
            return
        api("POST", "/admin/run-worker")
        flash(ok(res) if callable(ok) else ok)
        st.rerun()


def write(draft_call: tuple, path: str, body: dict, ok) -> None:
    try:
        draft = api(*draft_call[:2], **(draft_call[2] if len(draft_call) > 2 else {}))
    except RuntimeError as e:
        flash(f"⚠️ {e}")
        st.rerun()
    compose(draft, path, body, ok)


def email_text(a: dict) -> None:
    """What was written, and whether it went out."""
    m, sent = a.get("message"), a.get("sent") or {}
    if m and m["channel"] == "other":
        st.caption(f"Asked another way: {m['note']}")
    elif m:
        state = f"Emailed to {sent['to']}" if sent.get("channel") == "email" else "Simulated, not sent" if sent else f"Email to {m['to'] or 'an address still to be added'}"
        with st.expander(f"{state}: {m['subject']}"):
            st.text(m["body"])


def load_claim(path: str) -> None:
    """Load a ready-made claim and open it. The first time, the AI reads every file, so say what is happening."""
    try:
        with st.spinner("Loading. The AI is reading the files…"):
            st.session_state.case_id = api("POST", path)["case_id"]
    except (RuntimeError, httpx.HTTPError) as e:
        flash(f"⚠️ The claim did not load: {e}")
    st.rerun()


# ---------- sign in and sidebar ----------

PERSONAS = {
    "ada": ("Ada", "Claims handler", "Investigates claims, proposes actions and records decisions up to £10,000."),
    "sam": ("Sam", "Senior adjuster", "Approves higher-tier actions, decides up to £50,000 and runs the failure drill."),
    "sia": ("Sia", "SIU investigator", "The only role that can record a fraud decision. Reviews referrals."),
    "otto": ("Otto", "Auditor", "Read-only. Replays the case and verifies the hash chain."),
}
if "token" not in st.session_state:
    show("<style>section[data-testid='stSidebar'],[data-testid='collapsedControl']{display:none}</style>")
    show('<div class="login"><div class="brand"><i></i>ClaimLens</div>'
         '<h1>Find where the evidence <em>disagrees</em></h1>'
         '<p class="lead">Photos, documents, video and statements become one claim file. ClaimLens marks each contradiction, '
         'cites its source and suggests the next step. AI informs. Humans decide.</p></div>')
    st.markdown("##### Choose your role")
    for col, (uid, (name, role, blurb)) in zip(st.columns(4, gap="medium"), PERSONAS.items()):
        with col:
            show(f'<div class="persona"><b>{name}</b>'
                 f'<span class="role">{role}</span><p>{blurb}</p></div>')
            if st.button(f"Continue as {name}", key=f"login-{uid}", use_container_width=True, type="primary" if uid == "ada" else "secondary"):
                sign_in(uid)
                st.rerun()
    st.caption("Privacy-safe sample data. Sign-in here stands in for your company's single sign-on.")
    st.stop()

try:
    level = api("GET", "/health").get("api_level", 0)
except Exception as e:  # noqa: BLE001
    show(f'<div class="banner bad"><b>The dashboard cannot reach the API at {esc(API_URL)}.</b> Start it in another window with '
         f'<code>python -m uvicorn app.main:app</code>.<br><span class="small">{esc(type(e).__name__)}: {esc(str(e)[:160])}</span></div>')
    st.stop()
if level < NEEDS_API_LEVEL:
    show('<div class="banner bad"><b>The API is running older code than this dashboard.</b> Stop it (press Ctrl+C in its window) and start it again '
         'with <code>python -m uvicorn app.main:app</code>, then reload this page.</div>')
    st.stop()

with st.sidebar:
    show('<div class="brand"><i></i>ClaimLens</div><div class="tag">AI informs. Humans decide coverage, liability, settlement and fraud.</div>')
    me = st.session_state.user
    show(f'<div class="who"><b>{esc(USERS[me][0])}</b><span>{esc(USERS[me][1])}</span></div>')
    qcols = [*st.columns(2, gap="small"), *st.columns(2, gap="small")]
    for qcol, uid in zip(qcols, PERSONAS):
        if qcol.button(PERSONAS[uid][0], key=f"qs-{uid}", use_container_width=True,
                       type="primary" if uid == me else "secondary", help=f"{PERSONAS[uid][0]} — {PERSONAS[uid][1]}"):
            if uid != me:
                sign_in(uid)
                st.rerun()
    if st.button("Switch user", use_container_width=True):
        for k in ("token", "user", "case_id"):
            st.session_state.pop(k, None)
        st.rerun()
    st.divider()
    if "_go" in st.session_state:  # a button on another screen asked for this one
        st.session_state.screen = st.session_state.pop("_go")
    page = st.radio("Screen", ["Case workspace", "Work queue"], key="screen", label_visibility="collapsed")
    cases = api("GET", "/cases")
    if me != "otto" and st.button("+ Load sample case", use_container_width=True):
        load_claim("/admin/load-sample")
    if me != "otto":
        with st.expander("Load a problem claim"):
            line = None
            for p in api("GET", "/admin/problem-claims"):
                if p["line"] != line:
                    line = p["line"]
                    st.caption(line.capitalize())
                if st.button(p["title"], key=f"problem-{p['name']}", use_container_width=True, help=p["summary"]):
                    load_claim(f"/admin/load-sample?name={p['name']}")
    if cases:
        ids = [c["case_id"] for c in cases]
        default = ids.index(st.session_state.case_id) if st.session_state.get("case_id") in ids else len(ids) - 1
        label = lambda i: next(c["claim_number"] for c in cases if c["case_id"] == i)  # noqa: E731
        if len(ids) == 1:  # a one-option select is shown greyed out, so show the claim as text
            st.session_state.case_id = ids[0]
            show(f'<div class="who"><span>Case</span><b>{esc(label(ids[0]))}</b></div>')
        else:
            st.session_state.case_id = st.selectbox("Case", ids, index=default, format_func=label)

if st.session_state.get("_flash"):
    st.toast(st.session_state.pop("_flash"))

# ---------- work queue ----------

if page == "Work queue":
    st.markdown("## Work queue")
    names = {"mine": "My work", "unassigned": "Unassigned", "all": "Everyone"}
    scope = st.radio("Whose work", list(names), format_func=names.get, horizontal=True, index=2 if me == "otto" else 0, label_visibility="collapsed")
    find = st.text_input("Find a claim number", key="queue_find")
    size = 50
    ask = lambda offset: api("GET", "/queue", params={"scope": scope, "find": find[:64], "limit": size, "offset": offset})  # noqa: E731
    q = ask(0)
    if q["total"] > size:
        last = -(-q["total"] // size)
        number = st.number_input(f"Page (1 to {last})", 1, last, key=f"queue_page_{scope}_{find}")
        q = ask((number - 1) * size) if number > 1 else q
    st.caption(" · ".join(f"{names[k]}: {n}" for k, n in q["scopes"].items())
               + f" — here: {q['counts']['todo']} to do, {q['counts']['waiting']} waiting for others, {q['overdue']} overdue")
    if not q["items"]:
        st.info("Nothing here. Look under **Unassigned** or **Everyone**, or load a sample case in the sidebar.")
    tone = {"now": ("Do first", "bad"), "soon": ("Soon", "warn"), "later": ("Later", "muted")}
    for i in q["items"]:
        left, right = st.columns([5, 1])
        tag = pill(*tone[i["urgency"]]) if i["status"] == "todo" else pill("Decided" if i["status"] == "done" else "Waiting for others", "muted")
        lines = [t["text"] for t in i["todos"]] + [w["text"] for w in i["waits"]]
        with left:
            show(f'<div class="card"><h4>{esc(i["claim_number"])} {tag}</h4><span class="muted">{esc(" · ".join(i["why"]))} · '
                 f'{esc(i["owner_name"] or "Unassigned")}</span><br>{"<br>".join(esc(x) for x in lines)}</div>')
        with right:
            if st.button("Open", key=f"open-{i['case_id']}", use_container_width=True):
                st.session_state.case_id = i["case_id"]
                st.session_state["_go"] = "Case workspace"
                st.rerun()
            if me != "otto" and not i["owner"] and i["status"] != "done" and st.button("Take it", key=f"take-{i['case_id']}", use_container_width=True):
                do("POST", f"/cases/{i['case_id']}/assign", f"{i['claim_number']} is yours.", json={"owner": me})
            for t in i["todos"]:
                if me != "otto" and t["kind"] == "chase" and t["yours"] and st.button(
                        "Remind: " + t["text"].split(":")[0].removeprefix("Chase "), key=f"chase-{t['action_id']}", use_container_width=True):
                    write(("GET", f"/actions/{t['action_id']}/draft"), f"/actions/{t['action_id']}/remind", {}, "Reminder queued. If it cannot be delivered, this list will say so.")
    st.stop()

if not cases:
    st.markdown("## Welcome")
    show('<div class="banner info">No case yet. Press <b>Load sample case</b> in the sidebar to open a synthetic motor claim with photos, '
         "an estimate, a policy and two witness statements.</div>")
    st.stop()

# ---------- case header ----------

cid = st.session_state.case_id
case = api("GET", f"/cases/{cid}")
nm = lambda eid: case["evidence"].get(eid, {}).get("filename", str(eid)[:10])  # noqa: E731
c = case["case"]
wd = case["what_we_dont_know"]
pending = [a for a in case["actions"].values() if a["status"] == "pending_approval"]
failed = [a for a in case["actions"].values() if a["status"] == "failed"]
chips = "".join(f"<span>{esc(x)}</span>" for x in (f"{len(case['evidence'])} files", f"{len(case['facts'])} facts read", f"SLA {c.get('sla_days', '—')} days"))
show(f'<div class="hero"><div><p class="eyebrow">{esc(c.get("claim_type", "").replace("_", " "))}, policy {esc(c.get("policy_number"))}</p>'
     f'<div class="case-title">{esc(c.get("claim_number"))}</div>'
     f'<div class="meta">Loss reported {esc(str(c.get("loss_time", "")).replace("T", " ")[:16])} · {esc(c.get("loss_location"))}</div>'
     f'<div class="chips">{chips}</div></div>'
     f'<div class="tiles"><div class="tile {"warn" if wd["open_contradictions"] else "ok"}"><b>{wd["open_contradictions"]}</b><span>open contradictions</span></div>'
     f'<div class="tile {"warn" if wd["open_gaps"] else "ok"}"><b>{wd["open_gaps"]}</b><span>missing evidence</span></div>'
     f'<div class="tile"><b>{len(pending)}</b><span>awaiting approval</span></div>'
     f'<div class="tile {"ok" if case.get("decisions") else ""}"><b>{len(case.get("decisions", []))}</b><span>human decisions</span></div></div></div>')

_tl_preview = api("GET", f"/cases/{cid}/timeline")
_hs_preview = api("GET", f"/cases/{cid}/hypotheses")
_j_steps = [
    ("01", "Claim received", bool(c.get("claim_number"))),
    ("02", "Evidence ingested", len(case["evidence"]) > 0),
    ("03", "Timeline built", len(_tl_preview) > 1),
    ("04", "Sources & policy", len(_hs_preview) > 0),
    ("05", "Contradictions", len(case["issues"]) > 0),
    ("06", "Hypotheses", any(h.get("assessments") for h in _hs_preview)),
    ("07", "Human decided" if case.get("decisions") else "Actions / Decision", bool(case["actions"] or case.get("decisions"))),
]
_first_open = next((idx for idx, (_, _, done) in enumerate(_j_steps) if not done), -1)
show('<div class="journey">' + "".join(
    f'<div class="jstep {"done" if done else "now" if idx == _first_open else ""}">'
    f'<i>{"✓" if done else num}</i><span>{esc(lbl)}</span></div>'
    for idx, (num, lbl, done) in enumerate(_j_steps)
) + "</div>")

for a in failed:
    show(f'<div class="banner bad"><b>Needs attention:</b> {esc(a["action_type"].replace("_", " "))} {"may or may not have arrived" if a.get("maybe_sent") else "failed"} ({esc(a.get("error"))}).</div>')
    if me != "otto" and a["action_type"] in MAILED:
        if st.button("Check and send again", key=f"resume-{a['action_id']}"):
            write(("GET", f"/actions/{a['action_id']}/draft"), f"/actions/{a['action_id']}/resume", {}, "Trying again.")
    elif me != "otto" and st.button("Resume (same idempotency key, so the partner acts at most once)", key=f"resume-{a['action_id']}"):
        do("POST", f"/actions/{a['action_id']}/resume", "Resumed. The partner acts at most once.")

if case.get("checks_failed"):
    show('<div class="banner bad"><b>Checks did not finish:</b> the findings below may be out of date. Add or correct a file to run them again.</div>')
for e in case["evidence"].values():
    if e["status"] == "active" and e.get("read_problems"):
        show(f'<div class="banner {"bad" if e["unreadable"] else "warn"}"><b>{"Could not read" if e["unreadable"] else "Only partly read"} '
             f'{esc(e["filename"])}.</b> {esc(". ".join(e["read_problems"]))}. A person needs to check it.</div>')
        if me != "otto" and e.get("can_retry") and st.button("Try again", key=f"reread-{e['evidence_id']}"):
            do("POST", f"/cases/{cid}/evidence/{e['evidence_id']}/retry", "Reading the file again.")

tabs = st.tabs(TABS)

# ---------- investigation ----------

is_sample = str(c.get("claim_number", "")).startswith("CLM-2026-0142")  # the late files belong to the sample claim

with tabs[0]:
    tl = _tl_preview
    events = [t for t in tl if not t["label"].startswith("Policy")]
    loss = str(c.get("loss_time", ""))
    if me != "otto" and is_sample:
        have_inv = {e["filename"] for e in case["evidence"].values()}
        rem_late = [(fn, lbl) for fn, lbl in LATE if fn not in have_inv]
        if rem_late:
            show('<div class="demo-strip"><b>New evidence:</b> click to arrive late evidence and watch the event map, contradictions, and hypotheses update live.</div>')
            lcols = st.columns(len(rem_late), gap="small")
            for lcol, (fn, lbl) in zip(lcols, rem_late):
                if lcol.button(f"+ {lbl}", key=f"inv-late-{fn}", use_container_width=True):
                    do("POST", f"/cases/{cid}/sample-evidence", f"{lbl} arrived. Affected checks re-ran.", json={"name": fn})
    st.markdown("#### Event map")
    if not events:
        show('<div class="empty">No dated evidence yet.</div>')
    stops = ""
    for t in events:
        is_loss = t["label"] == "Reported loss"
        src = "" if t["source"] == "fnol" else chip(nm(t["source"]))
        delta = ""
        try:
            if not is_loss and loss and "T" in str(t["time"]) and not str(t["time"]).endswith("T00:00:00"):
                mins = int((datetime.fromisoformat(str(t["time"])) - datetime.fromisoformat(loss)).total_seconds() / 60)
                sign = "+" if mins >= 0 else "−"
                m = abs(mins)
                delta = f'<span class="delta">{sign}{m // 1440}d {m % 1440 // 60}h</span>' if m >= 1440 else (
                    f'<span class="delta">{sign}{m // 60}h {m % 60}m</span>' if m >= 60 else f'<span class="delta">{sign}{m} min</span>')
        except ValueError:
            pass
        cls = "loss" if is_loss else "conflict" if t.get("conflict") else "stale" if t["status"] != "current" else ""
        stops += (f'<div class="stop {cls}"><i class="dot"></i><time>{esc(str(t["time"]).replace("T", " ")[:16])}</time>'
                  f'<div class="what">{esc("REPORTED LOSS" if is_loss else t["label"])}</div>{src}<br>{delta}</div>')
    show(f'<div class="metro">{stops}</div>')
    show('<div class="mapcap">Stops are in time order, not to scale. The badge shows how far each is from the reported loss. Lime means it conflicts with the claim.</div>')
    left, right = st.columns([7, 5], gap="large")
    with left:
        st.markdown("#### Next best actions")
        ranked = api("GET", f"/cases/{cid}/next-actions")
        if not ranked:
            show('<div class="empty">Nothing to recommend: every open issue already has a request in flight.</div>')
        for n, r in enumerate(ranked[:5], 1):
            kind = (r["params"].get("kind") or r["params"].get("analysis") or "").replace("_", " ")
            title = f'{r["action_type"].replace("_", " ").capitalize()}' + (f": {kind}" if kind else "") + (f' from {who(r["params"]["from"])}' if r["params"].get("from") else "")
            why = FILE_ID.sub(lambda m: nm(m.group(0)), r["explanation"])
            box = st.container(border=True)
            a, b = box.columns([3.6, 1.2])
            a.markdown(f'<span class="rank">{n}</span><b>{esc(title)}</b>', unsafe_allow_html=True)
            a.markdown(f'<span class="muted small">{esc(r["params"].get("reason", ""))}</span><br><span class="small">Why: '
                       f'{esc(why)}</span>', unsafe_allow_html=True)
            b.markdown(f'<span class="score">score {r["score"]}</span>', unsafe_allow_html=True)
            mailed = r["action_type"] in MAILED
            if me != "otto" and b.button("Write request" if mailed else "Propose", key=f"prop-{r['semantic_key']}", type="primary" if n == 1 else "secondary"):
                said = lambda res: ("Already requested: no duplicate sent." if res.get("deduplicated")  # noqa: E731
                                    else "Allowed by policy. Sending now: see Actions for its status." if res["status"] == "approved" else "Needs approval first.")
                act = {"action_type": r["action_type"], "params": r["params"]}
                if mailed:
                    write(("POST", f"/cases/{cid}/draft", {"json": act}), f"/cases/{cid}/actions", act, said)
                else:
                    do("POST", f"/cases/{cid}/actions", said, json=act)
        run = api("GET", f"/cases/{cid}/agent-run")
        with st.expander("What each agent concluded on the last run"):
            for t in run["trace"]:
                st.markdown(f"**{t['agent']}** · {t['ms']} ms · {t['summary']}")

    with right:
        st.markdown("#### What we don't know")
        issues = api("GET", f"/cases/{cid}/issues")
        if not issues:
            show('<div class="banner ok">Nothing open.</div>')
        for i in sorted(issues, key=lambda i: {"high": 0, "medium": 1, "low": 2}[i["severity"]]):
            tone = {"high": "bad", "medium": "warn", "low": "muted"}[i["severity"]]
            show(f'<div class="card sev-{i["severity"]}">{pill(i["severity"].capitalize(), tone)}'
                 f'<span class="muted small">{esc(i["type"].replace("contradiction.", "").replace("attention.", "").replace("_", " "))}</span>'
                 f'<h4 style="margin-top:6px">{esc(i["title"])}</h4>'
                 + "".join(chip(nm(e)) for e in i["evidence"]) + f'<br>{epi("AI_INFERENCE")}<span class="muted small">rule {esc(i["key"].split(":")[0])}</span></div>')
        resolved = api("GET", f"/cases/{cid}/issues", params={"status": "resolved"})
        if resolved:
            with st.expander(f"{len(resolved)} resolved"):
                for i in resolved:
                    st.markdown(f"✓ {i['title']}  \n<span class='muted small'>{html.escape(i.get('resolved_reason', ''))}</span>", unsafe_allow_html=True)

        st.markdown("#### Actions")
        acts = list(case["actions"].values())[::-1]
        if not acts:
            show('<div class="empty">No actions yet.</div>')
        for a in acts:
            tone = {"executed": "ok", "approved": "info", "pending_approval": "warn", "failed": "bad", "rejected": "muted"}.get(a["status"], "muted")
            label = {"pending_approval": "Needs approval", "failed": "Needs attention"}.get(a["status"], a["status"].replace("_", " "))
            pol = "allowed automatically" if a["policy"]["verdict"] == "auto" else f"tier {a['policy'].get('tier')} approval"
            extra = (f" · ref {a['external_ref']}" if a.get("external_ref") else "") + (f" · resumed by {a['resumed_by']}" if a.get("resumed_by") else "")
            show(f'<div class="card"><b>{esc(a["action_type"].replace("_", " ").capitalize())}</b> {pill(label, tone)}<br>'
                 f'<span class="muted small">{esc(", ".join(f"{k}: {who(v)}" for k, v in a["params"].items() if k != "reason"))}</span><br>'
                 f'<span class="small">Policy: {pol}{esc(extra)}</span></div>')

# ---------- hypotheses ----------

with tabs[1]:
    show('<div class="banner info">Competing explanations, weighed by rules against the evidence. Support levels are labels, not probabilities, '
         "and none of this is a decision. Fraud is never a hypothesis here: only SIU decides fraud.</div>")
    hs = api("GET", f"/cases/{cid}/hypotheses")
    cols = st.columns(len(hs) or 1, gap="medium")
    for col, h in zip(cols, hs):
        label, tone = LEVEL[h["level"]]
        total = (h["supports"] + h["weakens"]) or 1
        with col:
            qs = "".join(f'<div class="q">{esc(q)}</div>' for q in h["open_questions"])
            wait = "".join(f'<div class="q">Waiting for {esc(w["action_type"].replace("_", " "))} ({esc(w["status"])})</div>' for w in h.get("awaiting", []))
            rev = ""
            if h.get("review"):
                rv = h["review"]
                rev = f'<div class="q" style="margin-top:8px">{epi("USER_INPUT")} {esc(rv["status"].replace("_", " "))} by {esc(rv["actor"])}: {esc(rv["reason"])}</div>'
            show(f'<div class="hyp {"bad" if h["level"] == "contradicted" else ""}">{pill(label, tone)}<h3>{esc(h["id"])} · {esc(h["title"])}</h3>'
                 f'<div class="muted small">{esc(h["statement"])}</div>'
                 f'<div class="bar"><i class="f" style="width:{100 * h["supports"] / total}%"></i><i class="a" style="width:{100 * h["weakens"] / total}%"></i></div>'
                 f'<div class="small"><b>▲ {h["supports"]} for</b> &nbsp; <b>▼ {h["weakens"]} against</b></div>{qs}{wait}{rev}</div>')
            if me != "otto":
                b1, b2 = st.columns(2)
                for btn, (status, text) in zip((b1, b2), (("favoured", "Favour"), ("set_aside", "Set aside"))):
                    with btn.popover(text, use_container_width=True):
                        why = st.text_input("Reason (required)", key=f"why-{h['id']}-{status}")
                        if st.button("Record", key=f"rec-{h['id']}-{status}", disabled=len(why.strip()) < 3):
                            do("POST", f"/cases/{cid}/hypotheses/{h['id']}/review", f"{h['id']} marked {text.lower()}. Recorded as your input; it decides nothing.",
                               json={"status": status, "reason": why})
    st.markdown("#### Evidence for and against each hypothesis")
    files = list(dict.fromkeys(a["evidence_id"] for h in hs for a in h["assessments"]))
    head_row = "<tr><th>Evidence</th>" + "".join(f'<th>{esc(h["id"])} · {esc(h["title"])}</th>' for h in hs) + "</tr>"
    body = ""
    for e in files:
        cells = ""
        for h in hs:
            mine = [a for a in h["assessments"] if a["evidence_id"] == e]
            cls = "" if not mine else "sup" if mine[0]["effect"] == "supports" else "wk"
            cells += f'<td class="{cls}">' + "".join(
                f'<b>{"▲ For" if a["effect"] == "supports" else "▼ Against"}</b>{" ×" + str(a["weight"]) if a["weight"] > 1 else ""}<br>{esc(a["reason"])}<br>'
                for a in mine) + "</td>"
        body += f"<tr><td>{chip(nm(e))}</td>{cells}</tr>"
    show(f'<table class="mx">{head_row}{body}</table>')
    st.markdown("#### How the hypotheses changed")
    log = sorted(((hh["id"], hh["title"], ch) for hh in hs for ch in hh["history"] if ch["from_level"] != ch["to_level"] or ch["added"] or ch["removed"]),
                 key=lambda x: -x[2]["seq"])
    for hid, title, ch in log[:14]:
        a, b = LEVEL.get(ch["from_level"] or "", ("New", "muted")), LEVEL[ch["to_level"]]
        arrow = pill(b[0], b[1]) if ch["from_level"] in (None, ch["to_level"]) else f'{pill(a[0], a[1])} → {pill(b[0], b[1])}'
        trig = "when the case opened" if ch["from_level"] is None else f'after {nm(ch["trigger"]) if str(ch["trigger"]).startswith("evv_") else ch["trigger"]}'
        show(f'<div class="card"><b>{esc(hid)} {esc(title)}</b> {arrow}<span class="muted small">{esc(trig)}</span><br>'
             + "".join(f'<span class="small" style="color:#1a7f55">+ {esc(r)}</span><br>' for r in ch["added"])
             + "".join(f'<span class="small" style="color:#9a6700">− {esc(r)}</span><br>' for r in ch["removed"]) + "</div>")

# ---------- evidence ----------

with tabs[2]:
    if me != "otto" and is_sample:
        st.markdown("##### Late evidence arrives")
        have = {e["filename"] for e in case["evidence"].values()}
        cols = st.columns(len(LATE))
        for col, (fname, label) in zip(cols, LATE):
            if col.button(label, key=f"late-{fname}", disabled=fname in have, use_container_width=True):
                do("POST", f"/cases/{cid}/sample-evidence", f"{label} arrived. Affected checks re-ran.", json={"name": fname})
    st.markdown("##### Files")
    evs = list(case["evidence"].values())
    for row in range(0, len(evs), 2):
        cols = st.columns(2, gap="medium")
        for col, e in zip(cols, evs[row:row + 2]):
            facts = [f for f in case["facts"] if f["evidence_id"] == e["evidence_id"] and f["status"] != "replaced"]
            to_check = [f for f in facts if f.get("unconfirmed")]
            tone = {"active": "ok", "superseded": "muted", "duplicate": "muted"}.get(e["status"], "muted")
            note = (f' · replaces {esc(nm(e["supersedes"]))}' if e.get("supersedes") else "") + (f' · replaced by {esc(nm(e["superseded_by"]))}' if e.get("superseded_by") else "")
            with col:
                show(f'<div class="card"><b>{esc(e["filename"])}</b> {pill(e["status"], tone)}<br>'
                     f'<span class="muted small">{esc(e["kind"].replace("_", " "))} · {e["size"]:,} bytes · sha256 {esc(e["sha256"][:12])}…{note}</span></div>')
                if me != "otto" and e["status"] == "active" and (to_check or e.get("read_problems")):
                    with st.form(f"confirm-{e['evidence_id']}"):
                        st.caption("Compare with the file, then correct or confirm. " + ". ".join(e.get("read_problems") or []))
                        shown = {f["field"]: ", ".join(map(str, f["value"])) if isinstance(f["value"], list) else
                                 {True: "yes", False: "no"}.get(f["value"], str(f["value"])) if isinstance(f["value"], bool) else str(f["value"])
                                 for f in to_check} | {k: "" for k in e.get("missing", [])}
                        typed = {k: st.text_input(k.replace("_", " ").capitalize(), v) for k, v in shown.items()}
                        why = st.text_input("Note (needed if something cannot be filled in)")
                        if st.form_submit_button("I checked these"):
                            do("POST", f"/cases/{cid}/evidence/{e['evidence_id']}/confirm", "Confirmed. Checks ran again.",
                               json={"values": {k: v for k, v in typed.items() if v.strip() != shown[k]}, "note": why or None})
                with st.expander(f"{len(facts)} facts read from it" if facts else "No structured facts (text is still searchable)"):
                    for f in facts:
                        quote = f.get("quote") or str(f.get("locator"))
                        show(f'<div class="small"><b>{esc(f["field"])}</b>: {esc(f["value"])}<br>{epi(f["epistemic_type"])}'
                             f'<span class="muted">{esc(str(quote)[:120])}</span></div><hr style="margin:6px 0;border:0;border-top:1px solid #e6e7e8">')

# ---------- policy and search ----------

with tabs[3]:
    st.markdown("#### Knowledge index (RAG)")
    ix = api("GET", f"/cases/{cid}/index")
    want = [f for f in ix["files"] if f["expected"]]
    indexed = sum(f["chunks"] > 0 for f in want)
    dims = ix["dimensions"]
    show(f'<div class="tiles" style="justify-content:flex-start;margin-bottom:10px">'
         f'<div class="tile {"ok" if indexed == len(want) else "warn"}"><b>{indexed}/{len(want)}</b><span>files indexed</span></div>'
         f'<div class="tile"><b>{ix["total_chunks"]}</b><span>chunks stored</span></div>'
         f'<div class="tile"><b>{dims}</b><span>numbers per vector</span></div></div>'
         f'<div class="muted small">Embedding: <b>{esc(ix["embedding"])}</b> · stored in ChromaDB at <code>{esc(ix["store"])}</code></div>')
    if ix["total_chunks"] == 0 or indexed < len(want):
        show('<div class="banner bad" style="margin-top:10px">Some files are not in the index, so search cannot find them. Press <b>Rebuild index</b> to retry and see the exact error.</div>')
    if me != "otto" and st.button("Rebuild index", key="reindex"):
        res = api("POST", f"/cases/{cid}/reindex")
        bad = [f"{r['filename']}: {r['error']}" for r in res["files"] if r["error"]]
        flash("Index rebuilt." if not bad else "⚠️ Indexing failed for " + "; ".join(bad)[:400])
        st.rerun()
    pick = st.selectbox("Look inside a file's chunks", [f["filename"] + f" ({f['chunks']} chunks)" for f in ix["files"] if f["chunks"]] or ["(nothing indexed)"])
    match = next((f for f in ix["files"] if f["chunks"] and pick.startswith(f["filename"] + " (")), None)
    if match:
        for ch in api("GET", f"/cases/{cid}/index/{match['evidence_id']}")[:6]:
            loc = f"page {ch['locator'].get('page')}" + (f" · clause {ch['locator']['clause']}" if ch["locator"].get("clause") else "")
            show(f'<div class="hit"><div class="ref">{esc(match["filename"])} · {esc(loc)} · chunk {esc(ch["id"].rsplit(":", 1)[1])}</div>{esc(ch["text"][:300])}'
                 f'<br><span class="muted small">vector of {ch["dimensions"]} numbers ({ch["nonzero"]} non-zero). Strongest: '
                 + ", ".join(f"#{v['dim']} = {v['value']}" for v in ch["vector_top"]) + "</span></div>")
    st.markdown("#### Policy clauses relevant to the findings")
    st.caption("Passages come from this case's current documents. Each one names its file and location. Retrieval finds text; it concludes nothing.")
    clauses = api("GET", f"/cases/{cid}/policy-clauses")["policy_clauses"]
    if not clauses:
        show('<div class="empty">None yet.</div>')
    for cl in clauses:
        show(f'<div class="clause"><div class="ref">Clause {esc(cl["clause"])} · {esc(cl["topic"].replace("_", " "))} · {esc(cl["filename"])} p.{esc(cl["page"])}</div><p>{esc(cl["text"])}</p></div>')
    st.markdown("#### Ask the documents")
    q = st.text_input("Search", placeholder="e.g. what is excluded for damage that was already there?", label_visibility="collapsed")
    scope = st.segmented_control("Where", ["case", "policy", "history", "knowledge"], default="case", selection_mode="single",
                                 format_func={"case": "All case documents", "policy": "Policy wording", "history": "Similar past claims",
                                              "knowledge": "Knowledge base"}.get) or "case"
    if q:
        hits = api("POST", f"/cases/{cid}/search", json={"query": q, "scope": scope})["hits"]
        if not hits:
            show('<div class="empty">No passage found.</div>')
        for h in hits:
            if h["source"] in ("case", "knowledge"):
                loc = h["filename"] + (f' · page {h["locator"]["page"]}' if h["locator"].get("page") else "") + (f' · clause {h["locator"]["clause"]}' if h["locator"].get("clause") else "")
                show(f'<div class="hit"><div class="ref">{esc(loc)} {" ".join(pill(m, "info") for m in h["matched"])}</div>{esc(h["text"])}</div>')
            else:
                show(f'<div class="hit"><div class="ref">{esc(h["claim_id"])} · {esc(h["year"])}</div><b>{esc(h["title"])}</b><br>{esc(h["text"])}<br><i>Outcome: {esc(h["outcome"])}</i></div>')
    st.markdown("#### Similar past claims")
    for h in api("GET", f"/cases/{cid}/similar-claims"):
        show(f'<div class="card"><b>{esc(h["title"])}</b> {pill(str(h["year"]), "muted")}<br><span class="small">{esc(h["outcome"])}</span></div>')
    st.caption("Past claims are synthetic and shown as context only, never as precedent.")

# ---------- approvals and audit ----------

with tabs[4]:
    st.markdown("#### Pending approvals")
    if not pending:
        show('<div class="empty">Nothing waiting.</div>')
    for a in pending:
        own = a["proposed_by"] == me
        show(f'<div class="card"><b>{esc(a["action_type"].replace("_", " ").capitalize())}</b> {pill("tier " + str(a["policy"].get("tier")), "warn")}<br>'
             f'<span class="muted small">{esc(", ".join(f"{k}: {who(v)}" for k, v in a["params"].items()))} · proposed by {esc(a["proposed_by"])}</span></div>')
        email_text(a)
        if a["action_type"] in MAILED and a.get("message", {}).get("channel") == "email" and not a["message"]["to"] and me != "otto":
            address = st.text_input("Email address to send it to", case["contacts"].get(a["params"].get("from") or "claimant", ""), key=f"addr-{a['action_id']}")
            if st.button("Save address", key=f"save-{a['action_id']}"):
                do("POST", f"/cases/{cid}/contacts", "Address saved.", json={"party": a["params"].get("from") or a["params"].get("to") or "claimant", "email": address})
        if own:
            st.caption("You proposed this, so someone else must approve it.")
        elif me != "otto" and st.button("Approve and send", key=f"ap-{a['action_id']}", type="primary"):
            do("POST", f"/actions/{a['action_id']}/approve", "Approved and sent to the gateway.", json={})
    st.markdown("#### Human decisions")
    decs = case.get("decisions", [])
    if not decs:
        show('<div class="empty">No human decisions recorded yet. Coverage, liability, settlement and fraud decisions are human-owned.</div>')
    for d in decs:
        amt = f" · £{d['amount']:,.2f}" if d.get("amount") is not None else ""
        show(f'<div class="card"><b>{esc(d["kind"].capitalize())}: {esc(d["outcome"])}</b>{esc(amt)} {epi("HUMAN_DECISION")}<br>'
             f'<span class="muted small">by {esc(d["actor"])} · {esc(d["rationale"])}</span></div>')
    st.markdown("#### Audit trail")
    chain = api("GET", f"/cases/{cid}/audit/verify")
    show(f'<div class="banner {"ok" if chain["ok"] else "bad"}">{"🔗 Hash chain intact: no event has been altered." if chain["ok"] else "⚠️ Hash chain broken."}</div>')
    audit = api("GET", f"/cases/{cid}/audit")
    kinds = st.pills("Show", list(EPI), default=list(EPI), selection_mode="multi", format_func=lambda k: EPI[k][1]) or list(EPI)
    st.dataframe([{"#": e["seq"], "When": str(e["recorded_at"]).replace("T", " ")[:19], "Event": e["type"], "Kind": EPI[e["epistemic_type"]][1],
                   "By": e["actor"]} for e in reversed(audit) if e["epistemic_type"] in kinds], hide_index=True, use_container_width=True, height=420)


# ---------- summary ----------

def summary_lines(sections: list) -> None:
    for sec in sections:
        show(f"<h5>{esc(sec['title'])}</h5>" + "".join(
            f'<div class="card">{esc(x["text"])}' + (f' <b>({esc(x["warn"])})</b>' if x["warn"] else "")
            + f'<br>{epi(x["type"])} {" ".join(chip(f["filename"]) for f in x["sources"])}</div>' for x in sec["lines"]))


with tabs[5]:
    draft = api("GET", f"/cases/{cid}/summary")
    signed = draft["signed"]
    made = f"pdf-{cid}-{draft['signature']}-{draft['times_signed']}"
    if st.button("Prepare signed PDF" if signed else "Prepare draft PDF"):
        st.session_state[made] = raw(f"/cases/{cid}/summary.pdf")
    if made in st.session_state:
        st.download_button("Download PDF", st.session_state[made], file_name=f"{case['case']['claim_number']}-summary.pdf", mime="application/pdf")
    if signed:
        st.markdown("#### Signed summary")
        st.caption(f"Signed by {signed['signed_by']} on {signed['recorded_at'].replace('T', ' ')[:16]} UTC")
        if signed["out_of_date"]:
            changes = [f"New: {x}" for x in signed["added"]] + [f"No longer applies: {x}" for x in signed["removed"]]
            show('<div class="banner warn"><b>The claim has changed since this was signed.</b> Check the draft below and sign again.<br>'
                 + "<br>".join(esc(x) for x in changes) + "</div>")
        st.text(signed["overview"])
        st.markdown(f"**View of {signed['signed_by']}**")
        st.text(signed["assessment"])
        if signed["left_out"]:
            with st.expander(f"{len(signed['left_out'])} left out by {signed['signed_by']}"):
                for x in signed["left_out"]:
                    st.text(x["text"])
    st.markdown("#### Draft of a new version" if signed else "#### Drafted summary")
    st.caption("Built line by line from the case record. No AI wrote any of it.")
    summary_lines(draft["sections"])
    if me != "otto":
        texts = {x["key"]: x["text"] for sec in draft["sections"] for x in sec["lines"]}
        with st.form(f"sign-{cid}-{me}-{draft['times_signed']}"):
            overview = st.text_area("Overview", draft["opening"], max_chars=10_000)
            left_out = st.multiselect("Leave out (kept, and listed as left out)", list(texts), format_func=texts.get)
            view = st.text_area("Your view of the claim", placeholder="What you make of it, what you recommend, and why", max_chars=10_000)
            if st.form_submit_button(f"Sign as {USERS[me][0]}", type="primary"):
                try:
                    api("POST", f"/cases/{cid}/summary", json={"signature": draft["signature"], "overview": overview, "assessment": view, "left_out": left_out})
                except RuntimeError as e:  # keep what was typed
                    st.error(str(e))
                else:
                    flash("Signed. It is in the audit trail under your name.")
                    st.rerun()
