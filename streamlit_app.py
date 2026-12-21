"""Streamlit investigation dashboard for ClaimLens. A thin client: every fact, rule and approval lives in the API.

Run:  streamlit run streamlit_app.py        (API_URL defaults to http://localhost:8000)
"""
import html
import os
import re

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000")
USERS = {"ada": ("Ada", "Claims handler"), "sam": ("Sam", "Senior adjuster"), "sia": ("Sia", "SIU investigator"),
         "otto": ("Otto", "Auditor, read-only")}
LEVEL = {"strong_support": ("Strong support", "ok"), "some_support": ("Some support", "info"),
         "contested": ("Contested", "warn"), "contradicted": ("Contradicted", "bad"), "untested": ("Untested", "muted")}
EPI = {"RECORDED_FACT": ("F", "Fact", "#1F7A70"), "AI_INFERENCE": ("I", "Inference", "#B7791F"),
       "USER_INPUT": ("U", "User input", "#3D5A8A"), "AUTOMATED_ACTION": ("A", "Automated", "#6B5B95"),
       "HUMAN_DECISION": ("H", "Human decision", "#A8402E")}
LATE = [("police_report.pdf", "Police report"), ("invoice_v1.pdf", "Invoice"), ("expert_report.pdf", "Expert report"),
        ("dashcam.mp4", "Dashcam video"), ("dashcam_meta.json", "Dashcam metadata"), ("estimate_v2.json", "Revised estimate")]
FILE_ID = re.compile(r"evv_\w+")
TABS = ["Investigation", "Hypotheses", "Evidence", "Policy and search", "Approvals and audit"]

st.set_page_config(page_title="ClaimLens", page_icon="🔎", layout="wide", initial_sidebar_state="expanded")

st.markdown("""<style>
:root{--ink:#14213D;--teal:#1F7A70;--amber:#B7791F;--red:#A8402E;--blue:#3D5A8A;--line:#DEDACE;--muted:#5A6577;--card:#FFFEFA}
#MainMenu,footer,[data-testid="stToolbar"],[data-testid="stDecoration"],.stDeployButton{display:none!important}
header[data-testid="stHeader"]{background:transparent}
.block-container{padding-top:1.4rem;padding-bottom:3rem;max-width:1320px}
h1,h2,h3{letter-spacing:-.01em;color:var(--ink)}
section[data-testid="stSidebar"]{background:#0F1B2D;border-right:0}
section[data-testid="stSidebar"] *{color:#E6EBF3}
section[data-testid="stSidebar"] [data-baseweb="select"] *{color:#14213D!important;-webkit-text-fill-color:#14213D!important;opacity:1!important}
section[data-testid="stSidebar"] label p{color:#9FB0C7!important;font-size:12px}
section[data-testid="stSidebar"] .stButton>button{background:#1B2A41;border:1px solid #2B3C58;color:#E6EBF3}
section[data-testid="stSidebar"] .stButton>button:hover{border-color:#5FD3C4;color:#5FD3C4}
section[data-testid="stSidebar"] [role="radiogroup"] label{padding:6px 10px;border-radius:8px}
section[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){background:#1F3350}
.brand{display:flex;align-items:center;gap:10px;font-size:22px;font-weight:700;margin:2px 0 4px}
.brand i{width:14px;height:14px;border-radius:50%;border:4px solid #5FD3C4;display:inline-block}
.tag{font-size:12px;color:#9FB0C7;line-height:1.4;margin-bottom:14px}
.who{background:#1B2A41;border-radius:10px;padding:10px 12px;margin:8px 0 4px}
.who b{display:block;font-size:14px}.who span{font-size:12px;color:#9FB0C7}
.eyebrow{font-size:12px;letter-spacing:.09em;text-transform:uppercase;color:var(--teal);font-weight:700;margin:0}
.case-title{font-size:38px;font-weight:700;margin:2px 0 2px;color:var(--ink);line-height:1.1}
.muted{color:var(--muted);font-size:14px}.small{font-size:13px}
.tiles{display:flex;gap:10px;justify-content:flex-end}
.tile{background:#14213D;color:#fff;border-radius:12px;padding:10px 16px;min-width:150px;white-space:nowrap}
.tile b{font-size:30px;line-height:1;display:block;color:#5FD3C4}.tile span{font-size:12px;color:#C9D3E3}
.tile.warn b{color:#F1B65B}.tile.ok b{color:#7BD8A4}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:10px}
.card h4{margin:0 0 4px;font-size:15px;color:var(--ink)}
.card.sev-high{border-left:5px solid var(--red)}.card.sev-medium{border-left:5px solid var(--amber)}.card.sev-low{border-left:5px solid #A9B0BC}
.pill{display:inline-block;font-size:12px;font-weight:600;border-radius:999px;padding:2px 10px;margin-right:6px}
.pill.ok{background:#DDEFEA;color:#145F55}.pill.info{background:#E4ECF7;color:#2E4A78}.pill.warn{background:#FBEBCF;color:#8A5A12}
.pill.bad{background:#F8DDD6;color:#8A3222}.pill.muted{background:#ECEAE3;color:#4B5565}
.chip{display:inline-block;font-size:12px;background:#EFEDE6;border-radius:6px;padding:1px 8px;margin:2px 4px 2px 0;color:#3A4556}
.epi{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--muted);margin-right:8px}
.epi b{display:inline-block;width:17px;height:17px;border-radius:50%;color:#fff;font-size:10px;text-align:center;line-height:17px}
.tl{border-left:2px solid var(--line);margin-left:6px;padding-left:18px}
.tl .row{position:relative;padding:0 0 14px}.tl .row:before{content:"";position:absolute;left:-25px;top:5px;width:10px;height:10px;
border-radius:50%;background:var(--teal);border:2px solid #F6F5F0}
.tl .row.conflict:before{background:var(--red)}.tl .row.stale{opacity:.55}
.tl time{font-size:12px;color:var(--muted);display:block}.tl .lbl{font-weight:600}
.conf{color:var(--red);font-size:12px;font-weight:600}
.rank{display:inline-flex;width:28px;height:28px;border-radius:50%;background:#14213D;color:#fff;font-weight:700;
align-items:center;justify-content:center;font-size:13px;margin-right:10px}
.score{font-size:12px;color:var(--muted)}
.hyp{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;height:100%}
.hyp{margin-bottom:8px}.hyp.bad{opacity:.82}.hyp h3{margin:6px 0 2px;font-size:19px}
.bar{display:flex;height:8px;border-radius:5px;overflow:hidden;background:#ECEAE3;margin:10px 0 4px}
.bar i{display:block}.bar .f{background:#1F7A70}.bar .a{background:#A8402E}
.q{font-size:13px;margin:3px 0;color:#2D3748}
table.mx{width:100%;border-collapse:collapse;font-size:13px;background:var(--card);border-radius:12px;overflow:hidden}
table.mx th{background:#E8E5DB;text-align:left;padding:9px 12px;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
table.mx td{padding:9px 12px;border-top:1px solid var(--line);vertical-align:top}
table.mx .sup{background:#E4F2EE}table.mx .wk{background:#F9E6D0}
.clause{background:#F2F7F6;border-left:5px solid var(--teal);border-radius:8px;padding:12px 16px;margin-bottom:10px}
.clause .ref{font-size:12px;color:var(--teal);font-weight:700;text-transform:uppercase;letter-spacing:.05em}
.clause p{margin:6px 0 0;font-size:15px;font-style:italic;color:#1D2B44}
.hit{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;margin-bottom:8px}
.hit .ref{font-size:12px;font-weight:700;color:var(--teal)}
.banner{border-radius:10px;padding:10px 14px;margin:0 0 12px;font-size:14px}
.banner.info{background:#E8EEF7}.banner.bad{background:#F8DDD6}.banner.ok{background:#DDEFEA}
.stTabs [data-baseweb="tab-list"]{gap:4px;border-bottom:1px solid var(--line)}
.stTabs [data-baseweb="tab"]{padding:10px 16px;font-weight:600;color:var(--muted)}
.stTabs [aria-selected="true"]{color:var(--ink)}
.stButton>button{border-radius:9px;font-weight:600}
.stButton>button[kind="primary"]{background:var(--teal);border-color:var(--teal)}
[data-testid="stExpander"]{background:var(--card);border-radius:10px}
.empty{color:var(--muted);font-size:14px;padding:6px 0}
</style>""", unsafe_allow_html=True)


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
    client = st.session_state.get("_client") or httpx.Client(base_url=API_URL, timeout=30)
    headers = {"Authorization": f"Bearer {st.session_state['token']}"} if st.session_state.get("token") else {}
    r = client.request(method, path, headers=headers, **kw)
    if r.status_code >= 400:
        detail = r.json().get("detail", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text
        raise RuntimeError(f"{r.status_code}: {detail}")
    return r.json()


def sign_in(user_id: str) -> None:
    client = st.session_state.get("_client") or httpx.Client(base_url=API_URL, timeout=30)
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


# ---------- sign in and sidebar ----------

with st.sidebar:
    show('<div class="brand"><i></i>ClaimLens</div><div class="tag">AI informs. Humans decide coverage, liability, settlement and fraud.</div>')
    if "token" not in st.session_state:
        who = st.selectbox("Sign in as", list(USERS), format_func=lambda u: f"{USERS[u][0]} · {USERS[u][1]}")
        if st.button("Sign in", type="primary", use_container_width=True):
            sign_in(who)
            st.rerun()
        st.stop()
    me = st.session_state.user
    show(f'<div class="who"><b>{esc(USERS[me][0])}</b><span>{esc(USERS[me][1])}</span></div>')
    if st.button("Switch user", use_container_width=True):
        for k in ("token", "user", "case_id"):
            st.session_state.pop(k, None)
        st.rerun()
    st.divider()
    page = st.radio("Screen", ["Case workspace", "All claims"], label_visibility="collapsed")
    cases = api("GET", "/cases")
    if me != "otto" and st.button("➕ Load sample case", use_container_width=True):
        st.session_state.case_id = api("POST", "/admin/load-sample")["case_id"]
        st.rerun()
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

# ---------- all claims ----------

if page == "All claims":
    st.markdown("## All claims")
    if not cases:
        st.info("No claims yet. Use **Load sample case** in the sidebar.")
    for c in cases:
        d = api("GET", f"/cases/{c['case_id']}")
        left, right = st.columns([5, 1])
        pend = sum(a["status"] == "pending_approval" for a in d["actions"].values())
        with left:
            show(f'<div class="card"><h4>{esc(c["claim_number"])} · {esc(d["case"].get("claim_type", "").replace("_", " "))}</h4>'
                 f'<span class="muted">{len(d["evidence"])} files</span> &nbsp; '
                 + pill(f'{d["what_we_dont_know"]["open_contradictions"]} contradictions', "warn")
                 + pill(f'{d["what_we_dont_know"]["open_gaps"]} missing', "info" if not d["what_we_dont_know"]["open_gaps"] else "bad")
                 + pill(f"{pend} awaiting approval", "info") + "</div>")
        if right.button("Open", key=f"open-{c['case_id']}", use_container_width=True):
            st.session_state.case_id = c["case_id"]
            st.rerun()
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
head, tiles = st.columns([5, 4])
with head:
    show(f'<p class="eyebrow">{esc(c.get("claim_type", "").replace("_", " "))} · policy {esc(c.get("policy_number"))}</p>'
         f'<div class="case-title">{esc(c.get("claim_number"))}</div>'
         f'<span class="muted">Loss reported {esc(str(c.get("loss_time", "")).replace("T", " ")[:16])} · {esc(c.get("loss_location"))}</span>')
with tiles:
    show(f'<div class="tiles"><div class="tile {"warn" if wd["open_contradictions"] else "ok"}"><b>{wd["open_contradictions"]}</b><span>open contradictions</span></div>'
         f'<div class="tile {"warn" if wd["open_gaps"] else "ok"}"><b>{wd["open_gaps"]}</b><span>missing evidence</span></div>'
         f'<div class="tile"><b>{len(pending)}</b><span>awaiting approval</span></div></div>')

for a in failed:
    show(f'<div class="banner bad"><b>Needs attention:</b> {esc(a["action_type"].replace("_", " "))} failed after retries ({esc(a.get("error"))}).</div>')
    if me != "otto" and st.button("Resume (same idempotency key, so the partner acts at most once)", key=f"resume-{a['action_id']}"):
        do("POST", f"/actions/{a['action_id']}/resume", "Resumed. The partner acts at most once.")

tabs = st.tabs(TABS)

# ---------- investigation ----------

with tabs[0]:
    left, right = st.columns([7, 5], gap="large")
    with left:
        st.markdown("#### Timeline")
        tl = api("GET", f"/cases/{cid}/timeline")
        if not tl:
            show('<div class="empty">No dated evidence yet.</div>')
        rows = ""
        for t in tl:
            src = "" if t["source"] == "fnol" else chip(nm(t["source"]))
            rows += (f'<div class="row {"conflict" if t.get("conflict") else ""} {"stale" if t["status"] != "current" else ""}">'
                     f'<time>{esc(str(t["time"]).replace("T", " ")[:16])}</time><span class="lbl">{esc(t["label"])}</span> {src}<br>'
                     f'{epi(t["epistemic_type"])}'
                     + ('<span class="conf">Before the reported loss: conflicts with the claim</span>' if t.get("conflict") else "")
                     + ("" if t["status"] == "current" else pill(t["status"], "muted")) + "</div>")
        show(f'<div class="tl">{rows}</div>')

        st.markdown("#### Next best actions")
        ranked = api("GET", f"/cases/{cid}/next-actions")
        if not ranked:
            show('<div class="empty">Nothing to recommend: every open issue already has a request in flight.</div>')
        for n, r in enumerate(ranked[:5], 1):
            kind = (r["params"].get("kind") or r["params"].get("analysis") or "").replace("_", " ")
            title = f'{r["action_type"].replace("_", " ").capitalize()}' + (f": {kind}" if kind else "") + (f' from {r["params"]["from"]}' if r["params"].get("from") else "")
            why = FILE_ID.sub(lambda m: nm(m.group(0)), r["explanation"])
            box = st.container(border=True)
            a, b = box.columns([5, 1])
            a.markdown(f'<span class="rank">{n}</span><b>{esc(title)}</b>', unsafe_allow_html=True)
            a.markdown(f'<span class="muted small">{esc(r["params"].get("reason", ""))}</span><br><span class="small">Why: '
                       f'{esc(why)}</span>', unsafe_allow_html=True)
            b.markdown(f'<span class="score">score {r["score"]}</span>', unsafe_allow_html=True)
            if me != "otto" and b.button("Propose", key=f"prop-{r['semantic_key']}", type="primary" if n == 1 else "secondary"):
                do("POST", f"/cases/{cid}/actions", lambda res: "Already requested: no duplicate sent." if res.get("deduplicated")
                   else "Allowed by policy and sent." if res["status"] == "approved" else "Needs approval first.",
                   json={"action_type": r["action_type"], "params": r["params"]})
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
                 f'<span class="muted small">{esc(i["type"].replace("contradiction.", "").replace("_", " "))}</span>'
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
                 f'<span class="muted small">{esc(", ".join(f"{k}: {v}" for k, v in a["params"].items() if k != "reason"))}</span><br>'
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
            qs = "".join(f'<div class="q">❓ {esc(q)}</div>' for q in h["open_questions"])
            wait = "".join(f'<div class="q">⏳ waiting for {esc(w["action_type"].replace("_", " "))} ({esc(w["status"])})</div>' for w in h.get("awaiting", []))
            rev = ""
            if h.get("review"):
                rv = h["review"]
                rev = f'<div class="q" style="margin-top:8px">{epi("USER_INPUT")} {esc(rv["status"].replace("_", " "))} by {esc(rv["actor"])}: {esc(rv["reason"])}</div>'
            show(f'<div class="hyp {"bad" if h["level"] == "contradicted" else ""}">{pill(label, tone)}<h3>{esc(h["id"])} · {esc(h["title"])}</h3>'
                 f'<div class="muted small">{esc(h["statement"])}</div>'
                 f'<div class="bar"><i class="f" style="width:{100 * h["supports"] / total}%"></i><i class="a" style="width:{100 * h["weakens"] / total}%"></i></div>'
                 f'<div class="small"><b style="color:#1F7A70">▲ {h["supports"]} for</b> &nbsp; <b style="color:#A8402E">▼ {h["weakens"]} against</b></div>{qs}{wait}{rev}</div>')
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
             + "".join(f'<span class="small" style="color:#1F7A70">+ {esc(r)}</span><br>' for r in ch["added"])
             + "".join(f'<span class="small" style="color:#A8402E">− {esc(r)}</span><br>' for r in ch["removed"]) + "</div>")

# ---------- evidence ----------

with tabs[2]:
    if me != "otto":
        st.markdown("##### Demo: late evidence arrives")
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
            facts = [f for f in case["facts"] if f["evidence_id"] == e["evidence_id"]]
            tone = {"active": "ok", "superseded": "muted", "duplicate": "muted"}.get(e["status"], "muted")
            note = (f' · replaces {esc(nm(e["supersedes"]))}' if e.get("supersedes") else "") + (f' · replaced by {esc(nm(e["superseded_by"]))}' if e.get("superseded_by") else "")
            with col:
                show(f'<div class="card"><b>{esc(e["filename"])}</b> {pill(e["status"], tone)}<br>'
                     f'<span class="muted small">{esc(e["kind"].replace("_", " "))} · {e["size"]:,} bytes · sha256 {esc(e["sha256"][:12])}…{note}</span></div>')
                with st.expander(f"{len(facts)} facts read from it" if facts else "No structured facts (text is still searchable)"):
                    for f in facts:
                        quote = f.get("quote") or str(f.get("locator"))
                        show(f'<div class="small"><b>{esc(f["field"])}</b>: {esc(f["value"])}<br>{epi(f["epistemic_type"])}'
                             f'<span class="muted">{esc(str(quote)[:120])}</span></div><hr style="margin:6px 0;border:0;border-top:1px solid #E7E4DA">')

# ---------- policy and search ----------

with tabs[3]:
    st.markdown("#### Policy clauses relevant to the findings")
    st.caption("Passages come from this case's current documents. Each one names its file and location. Retrieval finds text; it concludes nothing.")
    clauses = api("GET", f"/cases/{cid}/policy-clauses")["policy_clauses"]
    if not clauses:
        show('<div class="empty">None yet.</div>')
    for cl in clauses:
        show(f'<div class="clause"><div class="ref">Clause {esc(cl["clause"])} · {esc(cl["topic"].replace("_", " "))} · {esc(cl["filename"])} p.{esc(cl["page"])}</div><p>{esc(cl["text"])}</p></div>')
    st.markdown("#### Ask the documents")
    q = st.text_input("Search", placeholder="e.g. what is excluded for damage that was already there?", label_visibility="collapsed")
    scope = st.segmented_control("Where", ["case", "policy", "history"], default="case", selection_mode="single",
                                 format_func={"case": "All case documents", "policy": "Policy wording", "history": "Similar past claims"}.get) or "case"
    if q:
        hits = api("POST", f"/cases/{cid}/search", json={"query": q, "scope": scope})["hits"]
        if not hits:
            show('<div class="empty">No passage found.</div>')
        for h in hits:
            if h["source"] == "case":
                loc = f'{h["filename"]} · page {h["locator"].get("page")}' + (f' · clause {h["locator"]["clause"]}' if h["locator"].get("clause") else "")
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
             f'<span class="muted small">{esc(a["params"])} · proposed by {esc(a["proposed_by"])}</span></div>')
        if own:
            st.caption("You proposed this, so someone else must approve it.")
        elif me != "otto" and st.button("Approve and send", key=f"ap-{a['action_id']}", type="primary"):
            do("POST", f"/actions/{a['action_id']}/approve", "Approved and sent to the gateway.", json={})
    st.markdown("#### Audit trail")
    chain = api("GET", f"/cases/{cid}/audit/verify")
    show(f'<div class="banner {"ok" if chain["ok"] else "bad"}">{"🔗 Hash chain intact: no event has been altered." if chain["ok"] else "⚠️ Hash chain broken."}</div>')
    audit = api("GET", f"/cases/{cid}/audit")
    kinds = st.pills("Show", list(EPI), default=list(EPI), selection_mode="multi", format_func=lambda k: EPI[k][1]) or list(EPI)
    st.dataframe([{"#": e["seq"], "When": str(e["recorded_at"]).replace("T", " ")[:19], "Event": e["type"], "Kind": EPI[e["epistemic_type"]][1],
                   "By": e["actor"]} for e in reversed(audit) if e["epistemic_type"] in kinds], hide_index=True, use_container_width=True, height=420)
