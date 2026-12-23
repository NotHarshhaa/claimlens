"""The investigation engine: six small agents run as a LangGraph graph over one case.

    evidence -> contradiction -> gap -> hypotheses -> policy -> next_action

Each agent reads the projected case state and returns findings. None of them writes to the case or acts:
the worker records their findings as events, and any action still goes through the gateway and its approvals.
Rules do the arithmetic, dates and GPS. Retrieval finds the policy wording and past claims, with citations.
"""
import contextvars
import logging
import operator
import time
from typing import Annotated, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from . import hypotheses as hyp
from . import nba, rag, rules
from .config import settings
from .projection import current_facts

log = logging.getLogger("claimlens.agents")


# The projected case is large, so agents read it from here instead of carrying it in the checkpointed state.
_CASE: contextvars.ContextVar[dict] = contextvars.ContextVar("case_state")


class Investigation(TypedDict, total=False):
    case_id: str
    active_ids: list
    issues: dict
    clauses: list
    hypotheses: dict
    next_action: dict | None
    trace: Annotated[list, operator.add]


def _step(agent: str, started: float, summary: str, **extra) -> list[dict]:
    return [{"agent": agent, "summary": summary, "ms": round((time.perf_counter() - started) * 1000), **extra}]


# What each policy question is for, and when it matters to this case.
POLICY_TOPICS = [
    ("pre_existing_damage", "damage that existed before the loss pre-existing exclusion",
     lambda st, issues, h: h.get("H2", {}).get("level") in ("some_support", "strong_support", "contested")),
    ("reporting_time_limit", "tell us about the loss within days as soon as reasonably possible",
     lambda st, issues, h: bool(st["case"].get("loss_time"))),
    ("vehicle_on_schedule", "vehicle named on the policy schedule",
     lambda st, issues, h: any(k.startswith("vehicle-reg:") for k in issues)),
    ("policy_period", "loss or damage that happens before the policy period starts or after it ends",
     lambda st, issues, h: any(k.startswith("policy-dates:") for k in issues)),
    ("repair_scope", "repairs improve the vehicle beyond its condition before the loss reasonable cost of repair",
     lambda st, issues, h: h.get("H3", {}).get("level") in ("some_support", "strong_support", "contested")
     or any(k.startswith(("quantum", "arith")) for k in issues)),
    ("covered_event", "we only cover an event if the schedule lists it",
     lambda st, issues, h: any(k.startswith("event:") for k in issues)),
    ("sum_insured", "the most we pay is the sum insured, and a payment may be reduced if the property is underinsured",
     lambda st, issues, h: any(k.startswith(("underinsured:", "over-limit:")) for k in issues)),
    ("address_on_schedule", "loss or damage at an address that is not the insured address on the schedule",
     lambda st, issues, h: any(k.startswith("address:") for k in issues)),
    ("information_accuracy", "false or misleading information special investigations unit",
     lambda st, issues, h: any(i["type"].startswith("contradiction") and i["severity"] == "high" for i in issues.values())),
]


def evidence_agent(s: Investigation) -> dict:
    t = time.perf_counter()
    ev = _CASE.get()["evidence"].values()
    active = sorted(e["evidence_id"] for e in ev if e["status"] == "active")
    old = sum(e["status"] == "superseded" for e in ev)
    dup = sum(e["status"] == "duplicate" for e in ev)
    return {"active_ids": active, "trace": _step(
        "evidence", t, f"{len(active)} current files; {old} superseded kept for audit; {dup} duplicates not counted")}


def policy_agent(s: Investigation) -> dict:
    t = time.perf_counter()
    st = _CASE.get()
    # Reuse issues and hypotheses computed earlier in the graph instead of evaluating them twice.
    issues = s.get("issues") if "issues" in s else rules.evaluate(st)
    h = s.get("hypotheses") if "hypotheses" in s else hyp.assess(st)
    clauses = []
    for topic, query, relevant in POLICY_TOPICS:
        if not relevant(st, issues, h):
            continue
        try:
            hits = rag.search_case(s["case_id"], query, set(s["active_ids"]), kinds=["policy_wording"], k=1)
        except Exception:  # search can be down (a hosted embedding model, say); the other findings still stand
            log.exception("policy search failed")
            return {"clauses": _CASE.get()["agents"].get("policy_clauses", []),
                    "issues": {**issues, **rules.check_failed("policy_search")}, "trace": _step("policy", t, "search is unavailable")}
        if hits and hits[0]["locator"].get("clause"):
            clauses.append({"topic": topic, "evidence_id": hits[0]["evidence_id"], "filename": hits[0]["filename"],
                            "clause": hits[0]["locator"]["clause"], "page": hits[0]["locator"].get("page"),
                            "text": hits[0]["text"], "score": hits[0]["score"]})
    msg = (f"retrieved {len(clauses)} policy clauses: " + ", ".join(f"{c['clause']} ({c['topic']})" for c in clauses)
           if clauses else "no policy wording indexed yet, or no clause relevant to the findings")
    return {"clauses": clauses, "trace": _step("policy", t, msg)}


def contradiction_agent(s: Investigation) -> dict:
    t = time.perf_counter()
    found = rules.evaluate(_CASE.get())
    bad = [i for i in found.values() if i["type"].startswith(("contradiction", "anomaly", "duplicate"))]
    return {"issues": found, "trace": _step("contradiction", t, f"{len(bad)} contradictions, anomalies or duplicates")}


def gap_agent(s: Investigation) -> dict:
    t = time.perf_counter()
    gaps = [i["key"].split(":", 1)[1] for i in s["issues"].values() if i["type"].startswith("gap")]
    return {"trace": _step("gap", t, ("missing: " + ", ".join(gaps)) if gaps else "no required evidence missing")}


def hypothesis_agent(s: Investigation) -> dict:
    t = time.perf_counter()
    try:
        h = hyp.assess(_CASE.get())
    except Exception:  # keep the last hypotheses and say so, rather than lose every other finding
        log.exception("hypotheses failed")
        return {"hypotheses": {}, "issues": {**s["issues"], **rules.check_failed("hypotheses")},
                "trace": _step("hypotheses", t, "could not run")}
    return {"hypotheses": h, "trace": _step(
        "hypotheses", t, ", ".join(f"{k} {v['level'].replace('_', ' ')}" for k, v in h.items()))}


def next_action_agent(s: Investigation) -> dict:
    t = time.perf_counter()
    st = {**_CASE.get(), "issues": {k: {**v, "status": "open"} for k, v in s["issues"].items()},
          "hypotheses": s["hypotheses"]}
    ranked = nba.rank(s["case_id"], st)
    top = ranked[0] if ranked else None
    msg = (f"top: {top['action_type']} {top['params'].get('kind') or top['params'].get('analysis') or ''}".strip()
           + f" (score {top['score']})") if top else "nothing to recommend"
    return {"next_action": top and {"action_type": top["action_type"], "params": top["params"], "score": top["score"]},
            "trace": _step("next_action", t, msg)}


def _checkpointer():
    """Postgres checkpointing when the case database is Postgres; in-memory otherwise.
    The case itself is always rebuilt from the event log, so a lost checkpoint loses nothing."""
    if settings.database_url.startswith("postgresql"):
        try:
            from langgraph.checkpoint.postgres import PostgresSaver
            from psycopg import Connection

            conn = Connection.connect(settings.database_url.replace("postgresql+psycopg", "postgresql"),
                                      autocommit=True, prepare_threshold=0)
            # Its migrations use CREATE INDEX CONCURRENTLY, which waits for every open transaction. A lock
            # timeout keeps that from ever stalling a job; warm() below runs it before any job is open.
            conn.execute("SET lock_timeout = '5s'")
            saver = PostgresSaver(conn)
            saver.setup()
            conn.execute("RESET lock_timeout")
            return saver
        except Exception as e:  # never let checkpoint setup block an investigation
            log.warning("postgres checkpointing unavailable (%s); using memory", e)
    return MemorySaver()


def build():
    g = StateGraph(Investigation)
    for name, fn in [("evidence", evidence_agent), ("contradiction", contradiction_agent), ("gap", gap_agent),
                     ("hypotheses", hypothesis_agent), ("policy", policy_agent), ("next_action", next_action_agent)]:
        g.add_node(name, fn)
    order = ["evidence", "contradiction", "gap", "hypotheses", "policy", "next_action"]
    g.add_edge(START, order[0])
    for a, b in zip(order, order[1:]):
        g.add_edge(a, b)
    g.add_edge(order[-1], END)
    return g.compile(checkpointer=_checkpointer())


def prune_checkpoints(older_than_days: int = 30) -> int:
    """Delete old LangGraph checkpoints when running on PostgreSQL. Returns rows deleted (0 on memory saver)."""
    if not settings.database_url.startswith("postgresql"):
        return 0
    from psycopg import Connection

    with Connection.connect(settings.database_url.replace("postgresql+psycopg", "postgresql"),
                            autocommit=True) as conn:
        deleted = 0
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            cur = conn.execute(
                f"DELETE FROM {table} WHERE thread_id NOT IN ("
                f"  SELECT DISTINCT thread_id FROM checkpoints WHERE "
                f"  (checkpoint->>'ts')::timestamptz >= now() - make_interval(days => %s)"
                f")",
                (older_than_days,),
            )
            deleted += cur.rowcount or 0
        return deleted


_GRAPH = None


def warm() -> None:
    """Build the graph (and set up checkpoint tables) at startup, before any database transaction is open."""
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build()


def investigate(case_id: str, st: dict, run_id: str) -> Investigation:
    """Run all agents over the case as it is now. `run_id` names this run in the checkpoint thread."""
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build()
    thread = f"{case_id}:{run_id}"
    token = _CASE.set(st)
    try:
        return _GRAPH.invoke({"case_id": case_id, "trace": []}, {"configurable": {"thread_id": thread}})
    finally:
        _CASE.reset(token)
        if isinstance(_GRAPH.checkpointer, MemorySaver):
            _GRAPH.checkpointer.delete_thread(thread)  # in-memory runs are not kept; Postgres keeps them


def similar_claims(st: dict, k: int = 3) -> list[dict]:
    """Past claims worded like this one (its description plus its open issue titles). Context, not precedent."""
    open_titles = [i["title"] for i in st["issues"].values() if i["status"] == "open"]
    query = " ".join([st["case"].get("description", "")] + open_titles + [
        str(f["value"]) for f in current_facts(st, "expert_recommendation")])
    return rag.search_history(query, k=k, home=rules.is_property(st["case"]))
