"""Streamlit investigation dashboard for ClaimLens. A thin client: every fact, rule and approval lives in the API.

Run:  streamlit run streamlit_app.py        (API_URL defaults to http://localhost:8000)
"""
import os

import httpx
import pandas as pd
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000")
USERS = {"ada": "Ada, claims handler", "sam": "Sam, senior adjuster", "sia": "Sia, SIU investigator", "otto": "Otto, auditor"}
PAGES = ["Claims dashboard", "Evidence workspace", "Event timeline", "Contradictions and gaps", "Hypotheses",
         "Next best action", "Policy and search", "Approvals and audit"]
LEVEL = {"strong_support": "🟢 Strong support", "some_support": "🔵 Some support", "contested": "🟠 Contested",
         "contradicted": "🔴 Contradicted", "untested": "⚪ Untested"}
EPI = {"RECORDED_FACT": "Fact", "AI_INFERENCE": "Inference", "USER_INPUT": "User input",
       "AUTOMATED_ACTION": "Automated", "HUMAN_DECISION": "Human decision"}

st.set_page_config(page_title="ClaimLens", page_icon="🔎", layout="wide")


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


def act(label: str, method: str, path: str, ok: str, **kw) -> None:
    """A button that calls the API, runs the worker, and reports what happened."""
    if st.button(label, key=f"{method}{path}{kw}"):
        try:
            api(method, path, **kw)
            api("POST", "/admin/run-worker")
            st.success(ok)
            st.rerun()
        except RuntimeError as e:
            st.error(str(e))


def name_of(case: dict) -> "callable":
    return lambda eid: case["evidence"].get(eid, {}).get("filename", eid[:10])


# ---------- sidebar: who you are, which case ----------

with st.sidebar:
    st.title("🔎 ClaimLens")
    st.caption("AI informs. Humans decide coverage, liability, settlement and fraud.")
    if "token" not in st.session_state:
        who = st.selectbox("Sign in as", list(USERS), format_func=USERS.get)
        if st.button("Sign in"):
            sign_in(who)
            st.rerun()
        st.stop()
    st.write(f"Signed in as **{USERS[st.session_state.user]}**")
    if st.button("Switch user"):
        for k in ("token", "user", "case_id"):
            st.session_state.pop(k, None)
        st.rerun()
    page = st.radio("Screen", PAGES)
    cases = api("GET", "/cases")
    if st.session_state.user != "otto" and st.button("Load sample case"):
        st.session_state.case_id = api("POST", "/admin/load-sample")["case_id"]
        st.rerun()
    if cases:
        ids = [c["case_id"] for c in cases]
        default = ids.index(st.session_state.case_id) if st.session_state.get("case_id") in ids else len(ids) - 1
        chosen = st.selectbox("Case", ids, index=default, format_func=lambda i: next(c["claim_number"] for c in cases if c["case_id"] == i))
        st.session_state.case_id = chosen

if page == "Claims dashboard":
    st.header("Claims dashboard")
    if not cases:
        st.info("No claims yet. Use **Load sample case** in the sidebar.")
    rows = []
    for c in cases:
        d = api("GET", f"/cases/{c['case_id']}")
        rows.append({"Claim": c["claim_number"], "Type": d["case"].get("claim_type", "").replace("_", " "),
                     "Evidence": len(d["evidence"]), "Open contradictions": d["what_we_dont_know"]["open_contradictions"],
                     "Missing evidence": d["what_we_dont_know"]["open_gaps"],
                     "Awaiting approval": sum(a["status"] == "pending_approval" for a in d["actions"].values()),
                     "Deadline (days)": d["case"].get("sla_days")})
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    st.stop()

if not cases:
    st.info("Load the sample case from the sidebar first.")
    st.stop()

cid = st.session_state.case_id
case = api("GET", f"/cases/{cid}")
nm = name_of(case)
c = case["case"]
st.caption(f"{c.get('claim_type', '').replace('_', ' ')} · policy {c.get('policy_number')} · loss reported {c.get('loss_time')} · {c.get('loss_location')}")
st.title(c.get("claim_number", ""))
m1, m2, m3 = st.columns(3)
m1.metric("Open contradictions", case["what_we_dont_know"]["open_contradictions"])
m2.metric("Missing evidence", case["what_we_dont_know"]["open_gaps"])
m3.metric("Awaiting approval", sum(a["status"] == "pending_approval" for a in case["actions"].values()))

# ---------- screens ----------

if page == "Evidence workspace":
    st.header("Evidence workspace")
    sample_names = ["policy_wording.pdf", "police_report.pdf", "invoice_v1.pdf", "expert_report.pdf", "dashcam.mp4",
                    "dashcam_meta.json", "estimate_v2.json"]
    if st.session_state.user != "otto":
        a, b = st.columns([3, 1])
        pick = a.selectbox("Deliver a late sample document", sample_names[1:])
        if b.button("Deliver", use_container_width=True):
            try:
                api("POST", f"/cases/{cid}/sample-evidence", json={"name": pick})
                st.rerun()
            except RuntimeError as e:
                st.error(str(e))
    for e in case["evidence"].values():
        facts = [f for f in case["facts"] if f["evidence_id"] == e["evidence_id"]]
        badge = {"active": "🟢", "superseded": "⚪", "duplicate": "⚪"}.get(e["status"], "")
        with st.expander(f"{badge} {e['filename']} · {e['kind'].replace('_', ' ')} · {e['status']}"):
            st.caption(f"sha256 {e['sha256'][:16]}… · {e['size']} bytes · from {e.get('source', {}).get('system')}"
                       + (f" · replaces {nm(e['supersedes'])}" if e.get("supersedes") else "")
                       + (f" · replaced by {nm(e['superseded_by'])}" if e.get("superseded_by") else ""))
            if facts:
                st.dataframe(pd.DataFrame([{"Field": f["field"], "Value": str(f["value"]), "Quote or location": f.get("quote") or str(f.get("locator")),
                                            "Type": EPI[f["epistemic_type"]]} for f in facts]), hide_index=True, use_container_width=True)
            else:
                st.write("No structured facts extracted (the text is still searchable).")

elif page == "Event timeline":
    st.header("Event timeline")
    tl = api("GET", f"/cases/{cid}/timeline")
    st.dataframe(pd.DataFrame([{"When": t["time"], "What": t["label"], "Source": nm(t["source"]) if t["source"] != "fnol" else "claim form",
                                "Type": EPI[t["epistemic_type"]], "Status": t["status"],
                                "Conflict": "before the reported loss" if t.get("conflict") else ""} for t in tl]),
                 hide_index=True, use_container_width=True)

elif page == "Contradictions and gaps":
    st.header("Contradictions and gaps")
    issues = api("GET", f"/cases/{cid}/issues")
    if not issues:
        st.success("Nothing open.")
    for i in sorted(issues, key=lambda i: {"high": 0, "medium": 1, "low": 2}[i["severity"]]):
        icon = {"high": "🔴", "medium": "🟠", "low": "⚪"}[i["severity"]]
        st.markdown(f"{icon} **{i['title']}**  \n`{i['type']}` · {', '.join(nm(e) for e in i['evidence']) or 'no file yet'} · *Inference, rule {i['key'].split(':')[0]}*")
    with st.expander("Resolved"):
        for i in api("GET", f"/cases/{cid}/issues", params={"status": "resolved"}):
            st.write(f"✓ {i['title']} — {i.get('resolved_reason', '').replace('evv_', '')}")

elif page == "Hypotheses":
    st.header("Competing hypotheses")
    st.caption("Labels, not probabilities. None of this is a decision, and fraud is never a hypothesis here.")
    hs = api("GET", f"/cases/{cid}/hypotheses")
    for col, h in zip(st.columns(len(hs) or 1), hs):
        with col:
            st.subheader(f"{h['id']} {h['title']}")
            st.write(LEVEL[h["level"]])
            st.caption(h["statement"])
            st.write(f"▲ {h['supports']} for · ▼ {h['weakens']} against")
            for q in h["open_questions"]:
                st.write(f"❓ {q}")
            for w in h.get("awaiting", []):
                st.write(f"⏳ waiting for {w['action_type'].replace('_', ' ')} ({w['status']})")
    rows = [{"Evidence": nm(a["evidence_id"]), "Hypothesis": h["id"], "Effect": "▲ supports" if a["effect"] == "supports" else "▼ weakens",
             "Reason": a["reason"]} for h in hs for a in h["assessments"]]
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

elif page == "Next best action":
    st.header("Next best action")
    ranked = api("GET", f"/cases/{cid}/next-actions")
    run = api("GET", f"/cases/{cid}/agent-run")
    for n, r in enumerate(ranked[:6], 1):
        with st.container(border=True):
            left, right = st.columns([4, 1])
            kind = r["params"].get("kind") or r["params"].get("analysis") or ""
            left.markdown(f"**#{n} {r['action_type'].replace('_', ' ').title()} {kind.replace('_', ' ')}**"
                          + (f" from {r['params']['from']}" if r["params"].get("from") else ""))
            left.caption(f"Why: {r['explanation']}")
            if st.session_state.user != "otto" and right.button(f"Propose · score {r['score']}", key=r["semantic_key"]):
                try:
                    res = api("POST", f"/cases/{cid}/actions", json={"action_type": r["action_type"], "params": r["params"]})
                    api("POST", "/admin/run-worker")
                    st.success("Already requested." if res.get("deduplicated") else
                               "Allowed by policy and sent." if res["status"] == "approved" else "Waiting for approval.")
                    st.rerun()
                except RuntimeError as e:
                    st.error(str(e))
    with st.expander("What each agent concluded on the last run"):
        for t in run["trace"]:
            st.write(f"**{t['agent']}** ({t['ms']} ms): {t['summary']}")

elif page == "Policy and search":
    st.header("Policy and search")
    st.caption("Passages come from this case's current documents. Each one names its file and location.")
    clauses = api("GET", f"/cases/{cid}/policy-clauses")["policy_clauses"]
    st.subheader("Policy clauses relevant to the findings")
    for cl in clauses:
        st.info(f"**Clause {cl['clause']}** · {cl['topic'].replace('_', ' ')} · {cl['filename']} p.{cl['page']}\n\n{cl['text']}")
    if not clauses:
        st.write("None yet.")
    st.subheader("Ask the documents")
    q = st.text_input("Search", placeholder="e.g. what is excluded for damage that was already there?")
    scope = st.radio("Where", ["case", "policy", "history"], horizontal=True,
                     format_func={"case": "All case documents", "policy": "Policy wording", "history": "Similar past claims"}.get)
    if q:
        for h in api("POST", f"/cases/{cid}/search", json={"query": q, "scope": scope})["hits"]:
            where = (f"{h['filename']} · page {h['locator'].get('page')}" + (f" · clause {h['locator']['clause']}" if h["locator"].get("clause") else "")
                     if h["source"] == "case" else f"{h['claim_id']} · {h['year']}")
            st.markdown(f"**{where}**  \n{h['text']}" + (f"  \n*Outcome: {h['outcome']}*" if h["source"] == "history" else ""))
    st.subheader("Similar past claims")
    for h in api("GET", f"/cases/{cid}/similar-claims"):
        st.write(f"**{h['title']}** ({h['year']}): {h['outcome']}")

elif page == "Approvals and audit":
    st.header("Approvals and audit")
    pending = [a for a in case["actions"].values() if a["status"] == "pending_approval"]
    failed = [a for a in case["actions"].values() if a["status"] == "failed"]
    for a in failed:
        st.error(f"Needs attention: {a['action_type']} failed after retries ({a.get('error')}).")
        act("Resume", "POST", f"/actions/{a['action_id']}/resume", "Resumed with the same idempotency key.")
    st.subheader("Pending approvals")
    for a in pending:
        st.write(f"**{a['action_type']}** {a['params']} · tier {a['policy'].get('tier')} · proposed by {a['proposed_by']}")
        if a["proposed_by"] == st.session_state.user:
            st.caption("You proposed this, so someone else must approve it.")
        else:
            act("Approve", "POST", f"/actions/{a['action_id']}/approve", "Approved and sent.", json={})
    if not pending:
        st.write("Nothing waiting.")
    st.subheader("Audit trail")
    audit = api("GET", f"/cases/{cid}/audit")
    chain = api("GET", f"/cases/{cid}/audit/verify")
    st.write("🔗 Hash chain intact." if chain["ok"] else "⚠️ Hash chain broken.")
    kinds = st.multiselect("Show", list(EPI), default=list(EPI), format_func=EPI.get)
    st.dataframe(pd.DataFrame([{"#": e["seq"], "When": e["recorded_at"], "Event": e["type"], "Type": EPI[e["epistemic_type"]],
                                "By": e["actor"]} for e in audit if e["epistemic_type"] in kinds]),
                 hide_index=True, use_container_width=True)
