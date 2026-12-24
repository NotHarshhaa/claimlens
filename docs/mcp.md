# Let another AI agent read claims (MCP)

`scripts/mcp_server.py` gives other AI agents read-only access to ClaimLens through the
[Model Context Protocol](https://modelcontextprotocol.io), the open standard for connecting agents to tools. Any MCP client can use it:
Claude Desktop, Claude Code, an IDE, or an agent built with another framework.

## Set it up

1. Start ClaimLens: `.\start.cmd`. Note the port if it is not 8000.
2. Add this to the client's MCP settings, with your own folder. In Claude Desktop: **Settings > Developer > Edit Config**, then restart it.

```json
{
  "mcpServers": {
    "claimlens": {
      "command": "C:/path/to/claimlens/.venv/Scripts/python.exe",
      "args": ["C:/path/to/claimlens/scripts/mcp_server.py"],
      "env": { "CLAIMLENS_URL": "http://127.0.0.1:8000" }
    }
  }
}
```

On macOS or Linux the command is `.venv/bin/python`. Then ask, for example: "Which photo in claim CLM-2026-0142 was taken before the crash, and does the bill charge for that damage?"

## Tools

| Tool | What it returns |
|---|---|
| `list_claims` | Every claim, by number |
| `get_claim` | The claim in short lines, each marked as fact, inference or human decision, with its files |
| `claim_timeline` | Dated events in order, with sources |
| `next_best_actions` | What the app recommends next, and why |
| `search_claim` | Passages from the claim, its policy, past claims or the knowledge base, with file, page and clause |
| `investigation_report` | The AI team's reviewed findings, with quotes and what each agent cost |
| `ask_claim` | A checked answer to a question. Needs live AI |
| `verify_audit_trail` | Whether the event log's hash chain is intact |

## What it cannot do

- It signs in as the auditor, a read-only role, so the API itself refuses to change a claim. There is no tool to approve, decide, send or pay.
- `ask_claim` adds the question and answer to the claim's audit trail, as the chat in the app does.
- The client's own AI provider receives whatever the tools return. Use synthetic claims, or a provider you may send claim data to.
- With the demo sign-in turned off, set `CLAIMLENS_TOKEN` to a token for a read-only user. The app does not limit which claims a role can see.
