"""The MCP server, called by a real MCP client over the real API."""
import asyncio
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from app import worker
from tests.conftest import auth

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mcp_server.py"


@pytest.fixture
def server(client, monkeypatch):
    spec = importlib.util.spec_from_file_location("claimlens_mcp", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "_client", client)
    return mod


def use(target, *calls):
    """Connect as a client, list the tools, make the calls."""
    from mcp import Client

    async def go():
        async with Client(target) as c:
            tools = (await c.list_tools()).tools
            return tools, [await c.call_tool(name, args) for name, args in calls]
    return asyncio.run(go())


def data(result):
    assert not result.is_error, result.content
    out = result.structured_content
    return out["result"] if isinstance(out, dict) and set(out) == {"result"} else out


def test_an_agent_can_read_a_claim_but_change_nothing(client, server):
    ada = auth(client, "ada")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    worker.run_until_idle()
    number = client.get(f"/cases/{case}", headers=ada).json()["case"]["claim_number"]
    before = client.get(f"/cases/{case}", headers=ada).json()["as_of_seq"]
    tools, (claims, claim, times, steps, hits, report, audit) = use(
        server.server, ("list_claims", {}), ("get_claim", {"claim": number}), ("claim_timeline", {"claim": case}),
        ("next_best_actions", {"claim": number}), ("search_claim", {"claim": number, "query": "pre-existing damage", "scope": "policy"}),
        ("investigation_report", {"claim": number}), ("verify_audit_trail", {"claim": number}))
    assert number in {c["claim_number"] for c in data(claims)}
    assert "What does not add up" in [s["title"] for s in data(claim)["sections"]]
    assert data(times) and data(steps) and data(hits)[0]["locator"]["clause"] == "2.1"
    assert data(report) == {"status": "none"} or data(report)["status"] == "none"
    assert data(audit)["ok"]
    assert client.get(f"/cases/{case}", headers=ada).json()["as_of_seq"] == before
    assert not [t.name for t in tools if any(w in t.name for w in ("approve", "decide", "pay", "send", "propose"))]
    assert {t.name for t in tools if not t.annotations.read_only_hint} == {"ask_claim"}  # it is written to the audit trail


def test_its_sign_in_cannot_act_and_bad_names_go_nowhere(client, server):
    case = client.post("/admin/load-sample", headers=auth(client, "ada")).json()["case_id"]
    server.call("GET", "/cases")
    head = {"Authorization": f"Bearer {server._token}"}
    assert client.post(f"/cases/{case}/investigation", headers=head, json={}).status_code == 403
    assert client.post(f"/cases/{case}/actions", headers=head, json={"action_type": "request_evidence", "params": {}}).status_code == 403
    _, (path, chat) = use(server.server, ("get_claim", {"claim": "../admin/deliveries"}), ("ask_claim", {"claim": case, "question": "Who is it?"}))
    assert path.is_error and "no claim called" in path.content[0].text
    assert chat.is_error and "AI provider" in chat.content[0].text  # offline: it says why


def test_it_says_how_to_start_the_app_when_it_is_not_running():
    from mcp import StdioServerParameters

    # Started the way a client starts it, as its own program; port 9 has nothing behind it.
    params = StdioServerParameters(command=sys.executable, args=[str(SCRIPT)], env={"CLAIMLENS_URL": "http://127.0.0.1:9"})
    tools, (result,) = use(params, ("list_claims", {}))
    assert len(tools) == 8 and result.is_error and "python start.py" in json.dumps(result.content[0].text)
