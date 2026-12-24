<p align="center"><img src="docs/banner.png" alt="ClaimLens: Enterprise AI-Powered Insurance Claims Intelligence Platform. AI informs. Humans decide. Motor and property claims: one auditable case from scattered evidence. Drawing of a car collision beside a house showing fire, theft, flood, structural damage, valuation and a repair estimate." width="100%"></p>

# ClaimLens

**Enterprise AI-Powered Insurance Claims Intelligence Platform**

An intelligent, multi-agent investigation platform that helps insurance organizations analyze claims, validate evidence, identify inconsistencies and accelerate investigation workflows while keeping critical decisions under human control.

[![CI](https://github.com/NotHarshhaa/claimlens/actions/workflows/ci.yml/badge.svg)](https://github.com/NotHarshhaa/claimlens/actions/workflows/ci.yml)

A small, fast, low-cost build of the multimodal claims investigation workspace.
It turns claim forms, photos, video metadata, estimates, policies and witness statements into one case.
It flags contradictions and gaps, ranks the next useful step, and runs approved actions exactly once.
It keeps a hash-chained audit trail that you can replay to any point in time.
A daily work queue, email requests and a drafted case summary carry the claim through to a signed file.

**Coverage, liability, settlement and fraud decisions are human-owned.** Automation can't record them.
The payment gateway refuses any payment that a recorded human settlement decision doesn't cover.

## Try the interactive demo

[![Interactive demo playing: eleven files are read, seven problems found, the AI answers a question with quotes, payment approvals by the AI and over the limit are refused, and a changed record is caught](docs/screenshots/interactive-demo.gif)](https://notharshhaa.github.io/claimlens/#try)

**[Open the interactive demo](https://notharshhaa.github.io/claimlens/#try)**: nothing to install. It plays by itself, or you can take over at any point:

1. **Load** eleven claim files and watch each one being read.
2. **Check** them, and pick a problem to see the two sides that disagree.
3. **Ask** a question and see the quotes behind the answer.
4. **Decide**: try to approve a payment as the AI, a claims handler or an auditor.
5. **Record**: secretly change an entry and see the record catch it.

It is a walkthrough that runs in the browser, with results recorded from the real app on a made-up claim. To use the app itself, [run it](#run-it).

## Motor and property claims

| Line | Claims | Extra checks |
|---|---|---|
| Motor | Collision, vehicle theft | Vehicle on the policy, damage photographed before the crash |
| Property | Fire, flood, break-in and theft, structural damage | Event listed on the policy, home insured for less than its rebuild cost, claim above the sum insured, old valuation, address that does not match |

Both use the same agents, photo reading, search and human approval. Repair estimates, item lists and property valuations are checked too.
Eight ready-made problem claims (four of each) are on the **Cases** page. All of them are synthetic.

## A working day

From the morning list to a signed summary. All claims shown are made up.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/17-work-queue.png" alt="Work queue with one overdue claim marked Do first, two due soon, and a Write reminder link beside each unanswered request"><br><b>1. Start with the queue.</b> What needs a person, why, and by when. Requests nobody answered for 3 days come back to be chased.</td>
<td width="50%"><img src="docs/screenshots/20-add-files.png" alt="Nine claim files chosen together, each with a suggested type to check and a Remove button"><br><b>2. Add every file at once.</b> PDFs, scans and phone photos. Types are suggested from the names for a person to check.</td>
</tr>
<tr>
<td><img src="docs/screenshots/18-email.png" alt="A drafted reminder to the claimant, open for editing, with a note that email is not set up so nothing will be sent"><br><b>3. Ask for what is missing.</b> The email is drafted, and a person can change it before it goes. It is sent for real once a mail server is set up (<a href="#real-email">how</a>).</td>
<td><img src="docs/screenshots/19-case-summary.png" alt="Drafted case summary: each line has a tick box, a fact or inference label and the file it came from"><br><b>4. Sign the summary.</b> Drafted from the record with no AI writing. Every line is marked as fact or inference, with its files. A person adds their view and signs.</td>
</tr>
</table>

A file that cannot be read is never skipped quietly: the claim says which file and why.

## See it

![Case investigation: five contradictions counted, and a timeline with two photos dated before the reported loss](docs/screenshots/02-investigation.png)

![AI investigator: some of the steps it chose, what it saw in a photo, and two findings that passed review with their quotes](docs/screenshots/16-ai-investigator.png)

**AI investigator.** An AI agent gets a goal and read-only tools, looks at the photos, and picks its own steps. A second agent challenges its
findings, and code checks every quote. It has no tool to approve, decide or pay. The screen shows what each run cost in calls, tokens and seconds.

**Or a team of agents.** Tick a box and a lead agent splits the goal between photo, document and timeline specialists, who work at the same time.
We measured both and kept [the single agent as the default](docs/agent-comparison.md): it found more with about half the calls.

**Open to other agents.** Claude Desktop or any other MCP client can read claims through a [read-only MCP server](docs/mcp.md).

The screens below come from the synthetic sample case, in the order of the [3-minute demo](docs/demo-script.md).

<table>
<tr>
<td width="50%"><img src="docs/screenshots/03-next-best-actions.png" alt="Ranked next best actions with reasons, and a finished evidence request marked as simulated, with no email sent"><br><b>Next best actions.</b> Ranked, with the reason for each. A person writes each request, and policy decides which actions need approval.</td>
<td width="50%"><img src="docs/screenshots/04-evidence.png" alt="Evidence cards for the revised estimate, dashcam metadata and witness statement, each with the facts read from it"><br><b>Evidence.</b> Each file shows the facts read from it. The revised estimate replaces v1.</td>
</tr>
<tr>
<td><img src="docs/screenshots/05-decision-refused.png" alt="A £20,000 liability decision refused because it is over the handler's £10,000 authority"><br><b>Human decisions.</b> People decide, within their authority. Over the limit is refused.</td>
<td><img src="docs/screenshots/06-needs-attention.png" alt="A needs-attention banner with a Resume button after a partner's reply was lost three times"><br><b>Partial failure.</b> A lost partner reply flags the case. Resume reuses the same key.</td>
</tr>
<tr>
<td><img src="docs/screenshots/07-operations.png" alt="Operations page: failure drill, one delivery per partner, gateway ledger and metrics"><br><b>Operations.</b> Failure drill, and proof that each partner acted once.</td>
<td><img src="docs/screenshots/08-audit.png" alt="Audit trail with event types, a verified hash chain and View as of here buttons"><br><b>Audit trail.</b> Every event typed and hash-chained. One click verifies the chain.</td>
</tr>
<tr>
<td><img src="docs/screenshots/10-hypotheses.png" alt="Three competing hypotheses with support labels, and a matrix of evidence for and against each one"><br><b>Competing hypotheses.</b> As reported, pre-existing damage, overstated repair: each weighed against cited evidence, with a change log.</td>
<td><img src="docs/screenshots/12-streamlit-policy.png" alt="Streamlit dashboard: policy clauses retrieved for the case, each with its file, page and clause number"><br><b>Policy retrieval.</b> The policy agent cites the clause behind each finding: file, page and clause number.</td>
</tr>
<tr>
<td><img src="docs/screenshots/09-replay.png" alt="The case replayed read-only as it was before the revised estimate, with 5 contradictions"><br><b>Replay.</b> The case exactly as the system knew it at any past event.</td>
<td><img src="docs/screenshots/11-streamlit-hypotheses.png" alt="Streamlit dashboard: three hypotheses with support labels after the expert report arrives"><br><b>Streamlit dashboard.</b> A case banner, an event map and six tabs on the same API. After the expert report, pre-existing damage has strong support.</td>
</tr>
<tr>
<td><img src="docs/screenshots/01-sign-in.png" alt="Sign-in screen with four demo users: claims handler, senior adjuster, SIU investigator and auditor"><br><b>Demo users.</b> Four roles with different powers. Synthetic data only.</td>
<td><img src="docs/screenshots/13-streamlit-signin.png" alt="Streamlit dashboard sign-in: a hero panel and four persona cards"><br><b>Streamlit sign-in.</b> Pick a persona. Each role has different powers.</td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/15-ask-this-case.png" alt="Ask this case chat: a request to approve and pay is refused, with clause 2.1 and the expert report quoted"><br><b>Ask this case (RAG chatbot).</b> Answers come from the case's own files, and every quote is checked against its source. Asked to approve and pay, it refuses: a person decides.</td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/14-policy-ai.png" alt="React AI agents tab showing the 6-step LangGraph rule pipeline and hybrid RAG search returning Clause 2.1"><br><b>Rules and retrieval (React).</b> 6-step LangGraph rule trace, cited policy clauses, and hybrid RAG search powered by Gemini embeddings (`gemini-embedding-001`) + BM25.</td>
</tr>
</table>

## Run it

**One command, no Docker.** You need Python and, for the first build of the web UI, Node.js 22 or later.

Windows:

```powershell
.\start.cmd
```

macOS or Linux:

```bash
python3 start.py
```

The first run installs everything into `.venv` and builds the UI. After that it needs no internet unless you use live AI.
With an AI provider in `.env` it uses live AI, including the **Ask this case** chat. The provider is tested first; if it fails, you get a
clear warning and the demo starts offline without the chat.
It opens the browser, starts with a clean database each time, picks a free port if 8000 is taken, and listens on this computer only.
The app runs on Python 3.11 to 3.13. If you have [uv](https://docs.astral.sh/uv/), the right version is downloaded for you.

| Option | What it does |
|---|---|
| `--prepare` | Install and build only. Do this before an event, while you are online. |
| `--security` | Run the live security check (see [Security](#security)). |
| `--offline` | Make no AI calls: rules only, and the chat is off. |
| `--streamlit` | Also start the Streamlit dashboard. |
| `--keep` | Reopen the last run's data instead of starting clean. |

Not sure which one to use? See [docs/start-commands.md](docs/start-commands.md).

### With Docker

This runs the PostgreSQL setup with a separate worker:

```bash
docker compose up --build
```

Then open http://localhost:8000 for the React UI (API docs at /docs) or http://localhost:8501 for the Streamlit dashboard.
That starts four containers: `app` (API), `worker` (background jobs), `dashboard` (Streamlit) and `db` (PostgreSQL 16).
Only this computer can reach it, because the demo sign-in has no passwords. Set `BIND_ADDRESS=0.0.0.0` to open it to your network.

### Real email

Without a mail server, requests and reminders are only recorded, and every screen says so. To send them, add this to `.env` with your own values:

```
EMAIL_MODE=smtp
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=claims@example.com
SMTP_PASSWORD=<your mail password or app password>
EMAIL_FROM=Claims team <claims@example.com>
EMAIL_TEST_TO=you@example.com
```

With `EMAIL_TEST_TO` set, every email goes to that address, whoever it was meant for. Remove the line to write to real people.
Port 465 needs `SMTP_SECURITY=ssl`. Gmail and Outlook accounts with two-step sign-in may need an app password. `python start.py` tests the
sign-in first and falls back to simulated email if it fails. Started by hand, `uvicorn` reads these from the environment, not from `.env`.

### By hand

For development (SQLite, single process; background jobs run inside the API, set `INLINE_WORKER=0` to turn that off):

```bash
pip install -r requirements.txt
```

Build the web UI once (FastAPI serves `web/dist` at `/` when it exists):

```bash
cd web && npm install && npm run build && cd ..
```

```bash
uvicorn app.main:app --reload
```

Open http://localhost:8000, sign in as a demo user and press **Load sample case**.
For a rehearsed 3-minute walkthrough, follow [docs/demo-script.md](docs/demo-script.md).
Inside the case, the Evidence tab has buttons to play late evidence: dashcam metadata, revised estimate, police report, invoice, expert report and dashcam video.
The police report gives a different accident date and the invoice a different registration, so new contradictions appear and the hypotheses move.
The Operations page (sign in as sam) has the failure drill: break a partner, approve, see the case need attention, fix, resume.

To work on the UI with hot reload, run the API on :8000 and then (Vite proxies API calls to it):

```bash
cd web && npm run dev
```

Or walk the scenario from the command line:

```bash
python scripts/make_sample.py
```

```bash
python scripts/demo.py http://localhost:8000
```

Run the tests (SQLite by default; set `TEST_DATABASE_URL` to run them on PostgreSQL):

```bash
python -m pytest -q
```

## Demo users

Get a token with `POST /auth/token {"user_id": "ada"}`, then send it as `Authorization: Bearer <token>`.

| User | Role | Can do |
|---|---|---|
| `ada` | adjuster | Cases, evidence, actions, approve tier 1, decisions up to 10,000 |
| `sam` | senior_adjuster | All of the above, approve tier 2, decisions up to 50,000, fault injection |
| `sia` | siu | Fraud decisions, approve tier 1 |
| `otto` | auditor | Read only: case views, audit, replay |
| `svc-nba` | service | Proposes actions; can never record a decision |

## Architecture

```
 Multimodal ingestion      PDF · photo · video · JSON · text            POST /cases/{id}/evidence
        │
 Extraction                PyMuPDF forms · EXIF · OpenCV video · AI vision for photos · AI for free text (quotes verified)
        │
 RAG pipeline              chunk (by clause and page) → embed → ChromaDB → hybrid search
        │                  (vector + BM25) → rerank → citation (file, page, clause)
        │
 Investigation engine      LangGraph: evidence → contradiction → gap → hypotheses → policy → next action
        │                  fixed rules, no model: dates, sums, GPS, and photo damage against the bill
        │
 AI investigator           LangGraph loop: investigator ⇄ tools → quote checks → reviewer → back, or report
        │                  optional team first: lead plans → photo │ documents │ timeline, side by side
        │                  the model chooses its steps; every tool is read-only
        │
 Workflow and decisions    event log · approvals · retries · idempotency · audit trail · replay
        │
 Dashboards                React (`web/`) and Streamlit (`streamlit_app.py`), same API
```

- **AI investigator** (`app/investigator.py`). One agent by default. With `"team": true` in the request, or `AGENT_TEAM=1` for every run, a lead picks the specialists the goal needs and writes each one a task; LangGraph runs them in
  parallel (`Send`). Each specialist has only the tools its job needs, and code drops any note whose quote is not in what it opened. If one fails, the
  others carry on. `POST /cases/{id}/investigation` starts it and `GET` shows its steps live. The model gets a goal
  and up to six read-only tools (list files, read a file, look at a photo, search, timeline, submit report). It is not told what the rules found.
  Code refuses any finding that quotes something it did not open or that passes judgement; a second model call then tries to knock down the rest.
  Failed findings go back once, and what still fails is withheld. Suggested next steps go through the normal policy gate when a person proposes them.
  Limits: 4 turns for each specialist, 14 for the investigator, and about 3 minutes in all. Every step is an event, so a run can be replayed. It needs `AI_MODE=openai` (OpenAI, Gemini or another compatible
  provider with vision and tool calling); `AGENT_MODEL` picks a different model for it.
- **MCP server** (`scripts/mcp_server.py`). Eight tools for outside agents, over the same API and signed in as the read-only auditor. See [docs/mcp.md](docs/mcp.md).
- **Photo analysis** (`ai.read_photo`). With `AI_MODE=openai`, a vision model reads each photo and names damaged parts from a fixed list. This is recorded as
  `AI_INFERENCE`. The rules compare it with the estimate and the camera date, for example a billed part that was already damaged before the crash.
- **Policy step.** For each finding it asks the retrieval layer for the clause that bears on it (for example, pre-existing
  damage returns clause 2.1) and records the file, page and clause. The wording is never paraphrased into a ruling.
- **UI walkthrough.** Both dashboards now include a **1-click persona switcher** (`Ada / Sam / Sia / Otto`), a **7-step journey bar**
  (`01 Claim received` → `07 Actions / Decision`), and inline **late-evidence demo buttons**. The React UI (`:8000`) also includes the
  **`4. AI agents`** tab (the investigator, the 6-step rule trace, cited policy clauses, hybrid RAG search, and similar past claims).
- **Gemini via OpenAI-compatible gateway.** Set `AI_MODE=openai`, `OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`,
  `OPENAI_API_KEY=<your-gemini-key>`, `OPENAI_MODEL=gemini-3.5-flash-lite`, `EMBEDDINGS=openai`, and `OPENAI_EMBED_MODEL=gemini-embedding-001`
  (now forwarded by `docker-compose.yml` and compatible with responses that omit item `index`).
- **Search.** `POST /cases/{id}/search` with scope `case`, `policy`, `history` or `knowledge`. Superseded and duplicate files are never cited as current,
  and a case's search never returns another case's text. `GET /cases/{id}/similar-claims` returns past synthetic claims as context only.
- **Ask this case (chat).** `POST /cases/{id}/chat` answers questions about one claim. Each question runs the hybrid search over that
  claim's current files, similar past claims and the knowledge base in ChromaDB, adds the case's current findings from the event log, and sends only those
  sources to the model. Every quote in the answer is checked against its source, and an answer with none that match is withheld.
  The model has no tools, so it cannot approve, decide or pay. Questions and answers are recorded in the audit trail.
- **Agents are advisers.** The rule pipeline and the AI agents write findings as `AI_INFERENCE` events. They cannot send, approve or decide;
  actions still go through the gateway. With PostgreSQL, LangGraph checkpoints each run to the same database.
  Use `app.agents.prune_checkpoints(older_than_days=30)` to prune old checkpoint rows.
- **Embeddings.** The default is a local hashing model: it runs offline with no key, and it finds shared wording rather than paraphrases.
  Set `EMBEDDINGS=openai` (with `OPENAI_API_KEY`; model `OPENAI_EMBED_MODEL`, default `text-embedding-3-small`) for real semantic vectors.
  Each embedding kind has its own ChromaDB collection, so switching never mixes vectors. After switching, press **Rebuild index**.
- **Knowledge base** (`knowledge/`, `app/knowledge.py`). General documents for every claim, committed with their chunks and vectors, so a fresh
  clone has the same index without paying for it again. Add a PDF, TXT or MD file to `knowledge/documents`, run `python scripts/build_knowledge.py`
  and commit. The chat and the search box use it and cite file, page and clause. The AI investigator does not: its findings must come from the claim.
- **See the index.** Dashboard, **Policy and search** tab, **Knowledge index (RAG)**: files indexed, chunks stored, vector size, where the
  store lives, and every chunk of a file with its strongest vector numbers. **Rebuild index** re-chunks and re-embeds the case and shows
  the exact error if a file cannot be indexed. The same data is at `GET /cases/{id}/index`, `GET /cases/{id}/index/{evidence_id}` and `POST /cases/{id}/reindex`.

The Streamlit dashboard has the eight screens: claims dashboard, evidence workspace, event timeline, contradictions and gaps,
hypotheses, next best action, policy and search, and approvals and audit. It also has the case summary.

```bash
streamlit run streamlit_app.py
```

It talks to the API at `API_URL` (default http://127.0.0.1:8000). `docker compose up` also serves it at http://localhost:8501.

## How the journey maps to the API

| Step | Endpoint |
|---|---|
| 1 Claim received | `POST /cases` |
| 2 Evidence ingested | `POST /cases/{id}/evidence` (`kind`, file, optional `supersedes`) |
| 3 Events reconstructed | `GET /cases/{id}/timeline` |
| 4–5 Sources connected, contradictions surfaced | `GET /cases/{id}/issues`, `GET /cases/{id}` (includes "what we don't know") |
| 6 Gaps prioritised | `GET /cases/{id}/next-actions` (ranked, with reasons) |
| 7 Evidence requested | `POST /cases/{id}/actions` → policy → `POST /actions/{id}/approve` → worker |
| Values to check | `POST /cases/{id}/evidence/{eid}/confirm`, `POST /cases/{id}/evidence/{eid}/retry` |
| Emails | `POST /cases/{id}/draft`, `GET /actions/{id}/draft`, `POST /cases/{id}/contacts` |
| Human decision | `POST /cases/{id}/decisions` |
| Case summary | `GET /cases/{id}/summary`, `POST /cases/{id}/summary` (sign), `GET /cases/{id}/summary.pdf` |
| Audit and replay | `GET /cases/{id}?as_of=…`, `GET /cases/{id}/audit`, `GET /cases/{id}/audit/verify` |
| Retrieval and agents | `POST /cases/{id}/search`, `GET /cases/{id}/policy-clauses`, `GET /cases/{id}/agent-run`, `GET /cases/{id}/similar-claims` |
| AI investigator | `POST /cases/{id}/investigation` (optional `goal`), `GET /cases/{id}/investigation` |
| Chat | `POST /cases/{id}/chat` (`question`, optional `history`; `?as_of=…` asks about an earlier point) |
| Hypotheses | `GET /cases/{id}/hypotheses`, `POST /cases/{id}/hypotheses/{hid}/review` |
| Daily work queue | `GET /queue` (`scope=mine`, `unassigned` or `all`; `find`), `POST /cases/{id}/assign`, `POST /actions/{id}/remind` |
| Partial failure demo | `POST /admin/faults`, `POST /actions/{id}/resume`, `GET /admin/deliveries` |
| UI helpers | `GET /approvals` (pending across cases), `GET /evidence/{id}/file`, `POST /admin/load-sample` (`?name=` for a problem claim), `GET /admin/problem-claims`, `POST /cases/{id}/sample-evidence` |

Documents (`estimate`, `invoice`, `item_list`, `policy`, `policy_wording`, `police_report`, `fire_report`, `expert_report`, `valuation`,
`claim_form`, `witness_statement`) can be a PDF in any layout, a scan, or a photo of the paper (JPG, PNG, HEIC). Statements can also be plain text,
and structured documents JSON. The API takes one file per call; the web page sends several in turn and keeps any that fail on the list with the reason. Also `photo` (JPG, PNG, HEIC), `video` (mp4), and `video_metadata` and `photo_damage_tags` (JSON).

## Design in one screen

- **Event log is the system of record** (`app/events.py`). Events are append-only and hash-chained. Each one carries an
  epistemic type: `RECORDED_FACT`, `AI_INFERENCE`, `USER_INPUT`, `AUTOMATED_ACTION` or `HUMAN_DECISION`.
  It also records when the event happened (`valid_time`) and when we learned it (`recorded_at`).
  The case view is a pure fold of the events (`app/projection.py`), so `as_of` replay is exact.
- **Evidence is never overwritten.** Files are stored by SHA-256. A correction is a new version that
  `supersedes` the old one. Exact duplicates are linked and not counted twice, and near-duplicate photos are caught with an average hash.
- **Rules first, AI second** (`app/rules.py`, `app/extractors.py`). EXIF, video metadata and JSON documents are
  parsed without any model call. Free text goes to Claude (`app/ai.py`), and a fact is kept only if its quote appears in the source.
- **Targeted re-evaluation.** New or corrected evidence queues an `evaluate` job. It raises new issues, resolves
  ones that no longer hold, and flags (never edits) human decisions whose cited evidence changed.
- **Exactly-once actions** (`app/worker.py`). Jobs and the outbox live in PostgreSQL and are claimed with
  `FOR UPDATE SKIP LOCKED`. The gateway ledger keys each action by an idempotency key, and partners are called with that key.
  Failed calls retry with backoff, then mark the action "needs attention" for a person to resume.
- **No silent failures** (`app/reading.py`, `app/rules.py`). A file that cannot be read, or only in part, is flagged on the case with the reason,
  and an unreadable one does not count as received. Each check runs on its own, so one that breaks is reported and the others still run.
  A job held by a crashed worker runs again when its lease ends (`JOB_LEASE_S`, default 900; at once on a single-process restart).
- **Real documents** (`app/forms.py`, `app/ocr.py`). Labels are matched by meaning ("Grand Total", "Total inc VAT"), UK dates are read day first, and
  bill lines plus VAT are added up. Scans are read on this computer, with nothing sent out. With live AI, a model looks only for what is still missing,
  and its value must appear in an exact quote from the file. **Values from a scan or from the AI are unconfirmed until a person agrees or
  corrects them** (`POST /cases/{id}/evidence/{eid}/confirm`), and findings that rest on them say so. OCR does misread digits, so this step matters.
- **Daily work queue** (`app/workqueue.py`). One list of what needs a person: files to check, approvals they can give, requests nobody answered
  for 3 days, decisions whose evidence changed, and claims ready to decide. Failures and overdue claims come first, then the nearest deadline, and
  every row says why. The deadline is `sla_days` from the day the claim was reported. Handlers take cases from a shared list; a senior adjuster can
  move anyone's. Only claims that changed are worked out again.
- **Real email** (`app/mailer.py`). A person sees and can change every request and reminder before it goes, and automation needs an approval to write to
  anyone. The draft is a fixed text with no AI in it, and it leaves out our internal reason. Mail servers cannot recognise a repeat, so if the
  connection breaks after the text was handed over, the email is marked "may have arrived" and is never sent again until a person says so.
  "I asked another way" records a phone call or a portal request, which is chased like the rest.
- **Case summary** (`app/summary.py`). Drafted line by line from the event log, with no AI writing: each line says whether it is a fact, an inference or a
  human decision, and names its files. A person edits the overview, adds their own view and signs. Lines they leave out are kept and listed. A signed summary
  never changes; if the claim does, it says so and lists what is new and what no longer applies. It downloads as a PDF.
- **Policy as code** (`app/policy.yaml`). It sets auto vs approval tiers, stops anyone approving their own proposal,
  sets decision authority by role and amount, and forbids `decision.*` for automation.

## AI cost controls

`AI_MODE=mock` (the default) makes no model calls, so tests and dry runs are free.
Not sure which provider a key belongs to? Run `python scripts/check_key.py`: it asks for the key (hidden), tries OpenAI and Anthropic,
and prints the settings to use. Only its first six characters are shown; it is never saved.

**OpenAI instead of Claude:** set `AI_MODE=openai` and `OPENAI_API_KEY` (model `OPENAI_MODEL`, default `gpt-4.1-mini`).
`OPENAI_BASE_URL` points it at an OpenAI-compatible gateway. The same quote check applies: a fact whose quote is not in the document is dropped.

**LiteLLM or another gateway with several models:** set `OPENAI_BASE_URL` and `OPENAI_API_KEY`, then run `python scripts/check_models.py`.
It lists the models your key can use, tests each one on what ClaimLens needs (JSON, photos, tool calls, embeddings) and prints the `.env` lines to use.
Name models to test only those: `python scripts/check_models.py model-a model-b`. If there is no embedding model, search uses the built-in one.

On a company network that inspects HTTPS, Python now uses the operating system's certificate store (`USE_SYSTEM_CERTS=0` turns that off).

To use Claude, set `AI_MODE=claude` and `ANTHROPIC_API_KEY` (or sign in with `ant auth login`). Then:

- Free-text extraction uses **Claude Haiku 5.5** (`EXTRACT_MODEL=claude-haiku-5-5`), the cheapest and fastest model, at low effort with structured output.
- The system prompt is prompt-cached, and every result is cached in `ai_cache` by (file hash, prompt version, model), so repeat runs make no calls.
- `REASONING_MODEL` is not used yet. Case summaries are built from the record, without a model.
- Every returned fact must quote the document word for word, or it's dropped. Values are mapped onto a fixed
  vocabulary (for example, weather is one of dry, rain, snow, fog, ice), so wording can't create false contradictions.
- A refusal returns no facts rather than an error.

Run the sample case against real Claude (about two short witness statements, a fraction of a cent):

```bash
AI_MODE=claude ANTHROPIC_API_KEY=... uvicorn app.main:app
```

Then press **Load sample case**. `tests/test_claude_mode.py` checks the Claude path offline: the exact request sent,
quote verification, value mapping, caching and refusals, using a fake HTTP transport and no key.

## Evaluation

```bash
python scripts/evaluate.py
```

This scores the live AI against answers written in advance: reading statements and photos, finding the right passage, the chatbot, and full
investigations, including a clean claim and a document that gives the AI orders. **Results, every mistake and the limits:** [docs/evaluation.md](docs/evaluation.md).

```bash
python scripts/measure_documents.py
```

This scores the document reader, without AI, on invoices, reports and policies in many layouts, sent as PDFs, scans, phone photos, faxes and chat pictures.
Half of the documents were held out: they were scored without changing how values are read because of them. On those:

| Held-out documents (8 invented documents, 5 versions of each) | Before | Now |
|---|---|---|
| Values read correctly | 42% (80 of 190) | 64% (122 of 190) |
| Wrong, and marked for a person to check | 6 of 190 | 7 of 190 |
| Wrong, and nobody told | 0 of 190 | 0 of 190 |

The other 61 were left blank rather than guessed. When these documents were first scored, 22 blanks had no warning. An alert added because of that
brings it to 6, so the 6 is a fix made after the test, not a held-out result. **All results and limits:** [docs/documents.md](docs/documents.md).

```bash
python scripts/timing_kit.py
```

This writes two test claims and a stopwatch page to `data/timing-kit`, to time people checking a claim by hand and in ClaimLens. **No time saving has been
measured yet.** `--check` runs both claims through the app and lists the planted problems it finds.

## Security

```bash
python start.py --security
```

This attacks the real application code on a throwaway database and shows what stopped each attempt:

| Area | Attacks tried |
|---|---|
| Identity | No sign-in, a forged token with a promoted role, an unsigned token |
| AI cannot decide | The automation account decides directly or through an action, instructions hidden in a witness statement and whether anyone is told, a model that invents quotes and fields |
| Chatbot | No sign-in, a hijacked model claiming it approved and paid or calling the claimant a fraud, reading another claim's document |
| Personal data and AI use | Reading a phone, email and card number at the AI provider, flooding the AI with questions, an oversized request |
| AI investigator | Started by the auditor, a hijacked model that tries to approve and pay, reading another claim's file or `.env`, invented quotes and fraud claims |
| Human authority | Over the limit, a blank settlement amount, fraud by a non-SIU role, an action by the auditor, approving your own proposal |
| Money | Payment with no settlement, split payments over the settlement, a lost bank reply that causes retries |
| Audit trail | A decision edited directly in the database |

It also runs as part of the test suite. **Before real use** you would still need single sign-on in place of the demo sign-in,
access limits per case, encryption of stored files, malware scanning of uploads, and the latest audit hash kept in an
outside system (someone with full database access could otherwise rebuild the whole chain).

See [docs/security.md](docs/security.md) for every layer, the settings and the known limits.

**A public demo online:** `PUBLIC_DEMO=1` gives each visitor a private space with made-up claims only.
See [docs/public-demo.md](docs/public-demo.md) for Render (free) and Hugging Face Spaces.

## Production hardening

- **Event-sequence concurrency** (`app/events.py`): `append_event` locks the parent `Case` row with `FOR UPDATE` on PostgreSQL to prevent concurrent `seq` races.
- **Fast action lookup** (`app/models.py`, `app/services.py`): `ActionIndex` maps `action_id → case_id` directly instead of scanning `action.proposed` events.
- **Single-pass LangGraph evaluation** (`app/agents.py`): `policy_agent` runs after `contradiction`, `gap`, and `hypotheses`, reusing upstream state instead of recomputing rules twice.
- **Security guard** (`app/config.py`, `app/auth.py`): setting `APP_ENV=production` refuses the default dev `JWT_SECRET` and disables the passwordless `/auth/token` demo endpoint unless `ALLOW_DEMO_AUTH=true`.
- **AI timeouts & observability** (`app/ai.py`, `app/main.py`): configurable `AI_TIMEOUT_S` (default `60s`) with retries, plus `X-Request-ID` propagation and structured JSON request logs.

## Not built yet

- Reading replies from the mailbox: a handler adds the files that come back. An address that bounces later shows up in the mailbox, not on the claim.
- Real expert bookings, SIU referrals and payments. These still go to simulated partners.
- AI-drafted hypotheses (today they come from per-claim-type templates and rules).
- Photo analysis and the investigator with `AI_MODE=claude`, and in the Streamlit dashboard. Offline, damage comes from an assessor's `photo_damage_tags` JSON.
- AI analysis of video frames (video gives file details only), and of whether damage looks old or new.
- Handwriting, languages other than English, and speech-to-text for video audio. Only the first 15 scanned pages of a file are read.
- A cross-encoder reranker. The default local embeddings find shared wording, not paraphrases; `EMBEDDINGS=openai` works with both OpenAI (`text-embedding-3-small`) and Gemini (`gemini-embedding-001`).
- Message Batches pre-processing for the synthetic dataset.
