# Design Plan — Multimodal Claims Investigation & Evidence Intelligence

**Problem Statement 06 · Insurance track**
Working name: **ClaimLens**, an evidence-backed investigation workspace

---

## 1. Purpose, scope and guiding principles

### 1.1 What we are building
ClaimLens is an operational workspace that treats every piece of claim evidence as part of one case. Evidence includes forms, photos, video metadata, invoices, estimates, expert reports, policy documents and witness statements. The system:

1. Ingests evidence asynchronously from multiple systems and keeps every version, including late, corrected and conflicting ones.
2. Reconstructs a time-aware account of events and links every claim it makes to its source.
3. Surfaces contradictions, gaps, duplicates and stale data, and states the uncertainty for each.
4. Holds competing hypotheses and shows which evidence supports, weakens or changes each one.
5. Recommends the next most useful step (an evidence request, an analysis, coordination or a permitted action) and runs it under approval gates.
6. Re-evaluates only the affected conclusions when material evidence changes.
7. Keeps a complete, replayable audit trail of what the system knew, why it acted and what changed afterwards.

### 1.2 Hard boundary (non-negotiable)
**Coverage, liability, settlement and fraud decisions are human-owned.** The system may *inform* these decisions with evidence, indicators and hypotheses. It may never *make* them. This is enforced in three places:
- the **domain model**: `HumanDecision` records can be created only by an authenticated human principal whose role allows it;
- the **policy engine**: actions in the `decision.*` namespace have no automation path;
- the **UI and APIs**: AI output is always labelled as an inference and never written as a decision.

### 1.3 Design principles
| Principle | Implication |
|---|---|
| **Append-only truth** | Nothing is overwritten. Corrections are new versions linked by a `supersedes` relation. |
| **Epistemic separation** | Every assertion is typed as Recorded Fact, AI Inference, User Input, Automated Action or Human Decision. |
| **Bitemporal state** | We track *valid time* (when something happened in the world) and *transaction time* (when we learned it). This makes the question "what did we know on date X" answerable. |
| **Provenance by construction** | Each derived item stores the source spans, model and version, prompt hash and inputs it came from. |
| **Targeted invalidation** | A dependency graph re-evaluates only what a change affects. Stale conclusions are flagged and never kept silently. |
| **Exactly-once effects** | External actions go through an idempotent, outbox-backed action gateway. |
| **Configurable autonomy** | Action boundaries are policy-as-code, set per line of business, jurisdiction, role and amount. |


### 1.4 Hackathon build profile: small, fast, low cost
This is the build we deliver. Sections 3 to 17 describe the full enterprise target; the lean build keeps every design idea but runs it on far fewer moving parts.

| Enterprise target | Lean hackathon build | What we keep |
|---|---|---|
| Many services | **One FastAPI app** split into modules (ingestion, case store, reasoning, workflow, actions, audit), plus a **worker** started from the same image | Clear module boundaries, so services can be split out later |
| Kafka + outbox relay | **Outbox and job queue tables in PostgreSQL** (`SELECT … FOR UPDATE SKIP LOCKED`) | Transactional outbox, idempotent consumers |
| Temporal | **Case state machine and timer table in PostgreSQL**; the worker polls for due jobs and timers | Durable state, retries, deadlines, resume after crash |
| Neo4j, OpenSearch, pgvector | **PostgreSQL only**: recursive queries for the dependency graph, `tsvector` for search, no embeddings | Evidence graph, search |
| S3/MinIO with object lock | **Local volume**, files named by SHA-256 and written once | Immutable originals |
| OPA/Cedar | **YAML policy file** checked by a small Python function, with unit tests | Policy-as-code, no automation for `decision.*` |
| Keycloak OIDC | **JWT with seeded demo users and roles** (OIDC-ready interface) | Role- and authority-based checks |
| Prometheus/Grafana/Tempo | **JSON logs with case ID + Prometheus `/metrics`** | Traceability per case |
| Kubernetes, Helm, Terraform | **`docker compose up`**: app, worker, postgres | One-command deploy |

**AI cost and speed rules**
1. **Deterministic first.** EXIF (Pillow/exiftool), video metadata (ffprobe), PDF text (pdfplumber), arithmetic checks, perceptual hashes and the rule library run without any model call.
2. **Claude Haiku 5.5 (`claude-haiku-5-5`) for bulk extraction** with structured outputs (JSON schema) and span citations. List price is $0.10 input / $0.50 output per million tokens.
3. **Claude Opus 5.5 (`claude-opus-5-5`) at `low` effort, on demand only**: hypothesis drafting and case summaries, when a user clicks for them. List price is $4 / $20 per million tokens.
4. **Cache every model result by `(file SHA-256, prompt version, model)`**, so re-running the demo costs nothing. Use prompt caching for the shared system prompt and schemas.
5. **Pre-process the synthetic dataset with the Message Batches API** (50% cheaper, asynchronous); use live calls only for evidence uploaded during the demo.
6. Log tokens and cost per call, and show a running total on the ops page.

**Estimated Claude cost** (list prices, before caching): 25 claims × about 10 documents × about 4k input and 1k output tokens on Haiku 5.5 is about $0.25. Adding Opus 5.5 hypotheses and summaries for every claim (about 20k input and 3k output tokens each) is about $3.50. **About $5 or less for the whole dataset**, and close to zero for repeat runs. These are estimates, not a measured bill.

---

## 2. Personas and roles

| Role | Can do | Cannot do |
|---|---|---|
| **Claims Handler / Adjuster** | View case, accept/reject AI inferences, request evidence, approve low-tier actions | Coverage/settlement decision above authority limit |
| **Senior Adjuster / Team Lead** | All of the above plus approve higher-tier actions, record coverage/liability decisions within authority | Fraud referral closure |
| **SIU Investigator** | Fraud-indicator review, SIU referral decisions, restricted evidence | Settlement payments |
| **Expert / Appraiser (external)** | Upload reports and estimates on assigned tasks only | View the full case |
| **Auditor / Compliance** | Read-only audit replay, export | Any mutation |
| **System Admin** | Configure policies, connectors, thresholds (dual control) | Case decisions |
| **Service principals** (agents, connectors) | Scoped, short-lived permissions per tool | Anything in `decision.*` |

Authorization is **RBAC plus ABAC**: role combined with attributes such as authority limit, line of business, region, case sensitivity and conflict-of-interest flags. Policies are evaluated by OPA/Cedar.

---

## 3. High-level architecture

```
                ┌───────────────────────────────────────────────────────────────┐
                │                     Investigator Workspace (Web)                │
                │  Case board · Timeline · Evidence graph · Contradictions ·       │
                │  Hypotheses · Next-best-actions · Approvals inbox · Audit replay │
                └──────────────────────────────┬────────────────────────────────┘
                                               │ GraphQL/REST + SSE (OIDC)
┌──────────────────────────────────────────────┴───────────────────────────────────────┐
│                                   API Gateway / BFF                                    │
│          AuthN (OIDC) · AuthZ (OPA/Cedar) · rate limiting · request signing             │
└───────┬───────────────┬──────────────────┬───────────────────┬──────────────────┬─────┘
        │               │                  │                   │                  │
 ┌──────▼─────┐  ┌──────▼───────┐  ┌───────▼────────┐  ┌───────▼───────┐  ┌───────▼──────┐
 │ Ingestion  │  │ Case & Evid. │  │ Reasoning      │  │ Orchestration │  │ Audit &      │
 │ Service    │  │ Service      │  │ Services       │  │ (Temporal)    │  │ Replay Svc   │
 │ connectors │  │ event-sourced│  │ - Reconciler   │  │ long-running  │  │ hash-chained │
 │ normalizer │  │ aggregates   │  │ - Timeline     │  │ workflows,    │  │ ledger, time │
 │ dedupe     │  │ bitemporal   │  │ - Contradiction│  │ sagas, timers │  │ travel views │
 └──────┬─────┘  └──────┬───────┘  │ - Hypotheses   │  └───────┬───────┘  └───────▲──────┘
        │               │          │ - NBA engine   │          │                  │
        │               │          └───────┬────────┘          │                  │
        │        ┌──────▼──────────────────▼───────────────────▼─────┐            │
        │        │           Event Bus (Kafka) + Transactional Outbox │────────────┘
        │        └──────┬─────────────────────────────────┬──────────┘
        │               │                                 │
 ┌──────▼──────────┐ ┌──▼──────────────────┐   ┌──────────▼───────────┐
 │ Extraction /    │ │ Policy & Approval   │   │ Action Gateway        │
 │ Specialist AI   │ │ Engine (OPA/Cedar + │   │ idempotency keys,     │
 │ OCR, vision,    │ │ approval workflows) │   │ retries, circuit      │
 │ video-meta, NLP,│ └─────────────────────┘   │ breakers, timeouts    │
 │ LLM (Claude)    │                           └──────────┬───────────┘
 └─────────────────┘                                      │
                                         ┌────────────────▼──────────────────┐
                                         │ Mock external systems (simulated)  │
                                         │ Policy Admin · Claims Core · Repair│
                                         │ Network · Expert Panel · Comms/Email│
                                         │ · Payments (read-only/human-gated) │
                                         └────────────────────────────────────┘

Storage: PostgreSQL (event store + projections) · S3-compatible object store (WORM for originals)
         · Neo4j or Postgres graph tables (evidence graph) · OpenSearch (search) · pgvector (semantic)
```

### 3.1 Service responsibilities
| Service | Responsibility | Key patterns |
|---|---|---|
| **Ingestion** | Receive from connectors, uploads and email; virus scan; hash; store original as WORM; classify document type; detect exact or near duplicates | Idempotent receive keyed on `(source_system, source_ref, content_hash)` |
| **Extraction** | OCR, layout parsing, entity extraction, EXIF and video metadata parsing, image damage tagging, LLM structured extraction with field-level confidence | Versioned extractors; every field keeps its source span or bounding box |
| **Case & Evidence** | System of record. Event-sourced `Claim` aggregate holding evidence, assertions, links, tasks and decisions | CQRS, optimistic concurrency, bitemporal projections |
| **Reconciler** | Resolve entities (people, vehicles, parties, locations), align facts across sources, decide canonical values *with alternatives preserved* | Rules first, then probabilistic, then LLM adjudication with human confirmation |
| **Timeline** | Rebuild the event sequence from all temporal signals (form dates, EXIF, video timestamps, invoice dates, statements) | Interval reasoning; time precision attached to each event |
| **Contradiction & Gap Detector** | Rule-based and model-based checks; produces typed `Issue` objects | Deterministic rule library plus LLM "claim-check" with citations |
| **Hypothesis Manager** | Keep competing explanations and evidence-for/against matrices | Bayesian-style weighted support, shown as qualitative bands |
| **Next-Best-Action (NBA) Engine** | Rank candidate actions by expected value of information, deadlines, dependencies, cost and authority | Constraint filter, then scoring, then policy check, then proposal |
| **Orchestration** | Long-running case workflows, SLAs, timers, waits on external replies, compensation | Temporal (durable execution) |
| **Policy & Approval** | Action boundaries, approval tiers, segregation of duties, dual control | Policy-as-code, versioned and tested |
| **Action Gateway** | The only path to external side effects | Idempotency, outbox, retries with jitter, circuit breaker, dead-letter queue |
| **Audit & Replay** | Tamper-evident ledger; "as-of" reconstruction | Hash chain plus periodic anchoring; event replay into a sandbox projection |

---

## 4. Domain model (durable, versioned, provenance-first)

### 4.1 Core entities

```
Claim (aggregate root)
 ├── Policy snapshot(s)            ← versioned, effective-dated
 ├── Parties (insured, claimant, witness, third party, expert, repairer)
 ├── Assets (vehicle, property, item)        ← entity-resolved
 ├── EvidenceItem*                            ← logical piece of evidence
 │     └── EvidenceVersion*                   ← immutable; original blob + hash
 │           ├── supersedes → EvidenceVersion (correction)
 │           ├── duplicateOf → EvidenceVersion (near/exact dup)
 │           └── Extraction* (extractor id+version, fields w/ spans & confidence)
 ├── Assertion*                               ← atomic claim about the world
 │     (subject, predicate, object, valid_time, epistemic_type, confidence,
 │      provenance[], status: active|superseded|disputed|retracted)
 ├── TimelineEvent*                           ← derived; references Assertions
 ├── Issue*  (Contradiction | Gap | Stale | Duplicate | Anomaly)
 ├── Hypothesis*  ↔ EvidenceLink(supports|weakens|neutral|changes, weight, rationale)
 ├── Task / EvidenceRequest*                  ← with idempotency key & SLA
 ├── ActionProposal* → Approval* → ActionExecution*
 ├── HumanDecision*                           ← coverage/liability/settlement/fraud
 └── Deadline*                                ← regulatory, contractual, internal
```

### 4.2 Epistemic typing (required on every assertion and record)
| Type | Example | Created by | Mutable? |
|---|---|---|---|
| `RECORDED_FACT` | "Invoice INV-552 total = £4,310" (taken from the document) | Extraction with source span | No. Superseded only by a new source version |
| `AI_INFERENCE` | "Damage pattern consistent with low-speed rear impact (0.72)" | Specialist model or LLM | No. Can be accepted, rejected or retracted |
| `USER_INPUT` | "Adjuster notes insured confirmed on phone that the car was parked" | Human | No. Can be amended as a new version |
| `AUTOMATED_ACTION` | "Requested dashcam footage from claimant via portal" | Action Gateway | No |
| `HUMAN_DECISION` | "Liability accepted 50/50" | Authorised human only | No. Can be revised by a new decision with a reason |

The UI uses a distinct badge, colour and icon for each type, and exports carry the type. An AI inference never changes type silently. A human must **adopt** it, which creates a separate `USER_INPUT` or `HUMAN_DECISION` that cites the inference.

### 4.3 Provenance record
```json
{
  "provenance_id": "prv_…",
  "source": { "system": "repair-network", "ref": "EST-9912", "evidence_version_id": "evv_…",
              "content_sha256": "…", "received_at": "2026-03-04T10:12:00Z" },
  "locator": { "page": 2, "bbox": [102,340,410,372] } | { "char_span": [1203,1290] } | { "frame_ts": "00:00:14.2" },
  "derivation": { "kind": "extractor|model|rule|human", "id": "invoice-extractor", "version": "3.4.1",
                  "model": "claude-…", "prompt_hash": "…", "inputs": ["asr_…","asr_…"] },
  "actor": { "principal": "svc:extraction", "on_behalf_of": null },
  "recorded_at": "2026-03-04T10:12:07Z"
}
```

### 4.4 Event store and bitemporality
- **Event store** in PostgreSQL: `case_events(case_id, seq, event_type, payload jsonb, valid_from, valid_to, recorded_at, actor, causation_id, correlation_id, prev_hash, hash)`.
- **Projections** (read models): current case view, timeline, issue list, hypothesis matrix, task board, and audit views. Every projection can be rebuilt by replaying events.
- **As-of query**: `GET /cases/{id}/state?as_of_recorded=2026-03-05T09:00Z` replays events up to that transaction time and shows exactly what the system knew then.
- **Snapshots** every N events speed up replay. Snapshots are verified against the hash chain.

### 4.5 Representing late, corrected and conflicting evidence
| Scenario | Representation |
|---|---|
| **Late arrival** | New `EvidenceVersion` with an early `valid_time` and a late `recorded_at`. The Timeline re-inserts it, and the dependency graph invalidates downstream items. |
| **Correction** (e.g. revised estimate) | New version `supersedes` the old one. The old one stays queryable. Assertions derived from it move to `superseded`. |
| **Conflict across systems** (e.g. different loss dates in FNOL and Claims Core) | Both assertions stay `active` and are linked by a `Contradiction` issue. The canonical value is *unresolved* until a rule or a human resolves it. |
| **Duplicate** (same photo resent, same invoice from two channels) | `duplicateOf` link (exact via SHA-256, near via perceptual hash for images and SimHash for text). Duplicates are not double-counted in totals. |
| **Retraction** (witness withdraws a statement) | `Retraction` event. The assertion's status becomes `retracted` and dependants are re-evaluated. |

---

## 5. Evidence ingestion and extraction (per modality)

| Modality | Pipeline | Key outputs | Integrity checks |
|---|---|---|---|
| **Claim form (FNOL)** | Structured JSON or PDF → layout OCR → field mapping | Loss date/time, location, parties, description, vehicle or property | Required-field completeness, format validation |
| **Photographs** | EXIF parse → perceptual hash → vision model damage tagging → scene and location cues | Capture time, GPS, device, damaged parts, severity band | EXIF vs. reported time and location; reuse detection (pHash against case and portfolio); edit-software tags |
| **Video metadata** | Container metadata (creation time, duration, codec, device, GPS track) → optional keyframe sampling | Timestamps, GPS path, speed (dashcam) | Metadata vs. narrative; gaps in recording; timezone normalisation |
| **Invoices** | OCR → line-item extraction → vendor normalisation → arithmetic check | Vendor, dates, line items, VAT, totals | Totals recompute; duplicate invoice number; vendor in network?; date before loss? |
| **Estimates** | Same as invoices, plus mapping of parts and labour to a damage taxonomy | Parts, labour hours, rates | Parts vs. photo-tagged damage; rate vs. benchmark; revisions compared |
| **Expert reports** | Section segmentation → findings extraction → cited-figure extraction | Cause, opinion, quantum, caveats | Report date vs. inspection date; opinion vs. photos; expert qualification |
| **Policy documents** | Clause segmentation → coverage, exclusion and limit extraction → effective-date normalisation | Coverage sections, deductibles, limits, exclusions, endorsements | Policy in force on loss date (flagged for a human to confirm, never decided) |
| **Witness narratives** | Transcript/text → event extraction (who/what/when/where) → claim-level statements | Statements with time anchors and certainty markers | Consistency with other witnesses, physical evidence and timeline |

**Extraction contract.** Each extracted field carries `{value, normalized_value, confidence, provenance.locator, extractor_version}`. If confidence falls below a configurable threshold, the field becomes a `Gap(kind=low_confidence)` and is sent for human verification.

**LLM usage pattern.** LLMs produce structured output against a JSON schema. A field is accepted only if its cited span exists in the source. A post-validator checks this, and uncited claims are dropped. Prompt templates are versioned and their hashes go into provenance.

---

## 6. Event reconstruction (timeline)

1. Collect every assertion with a temporal component and normalise it to UTC with a **precision** (exact, minute, hour, day, approximate or "before X").
2. Represent each event as an **interval** `[earliest, latest]` instead of a point, so that uncertainty stays visible.
3. Apply **Allen interval constraints** (before, after, during, overlaps) derived from sources such as "estimate issued after inspection" or "photo taken after loss".
4. Run a constraint solver to detect impossible orderings, which become `Contradiction(kind=temporal)`.
5. Render a multi-lane timeline: one lane per source type, a reconciled lane, and conflict markers. Clicking any event opens its sources.

---

## 7. Reconciliation, contradictions, gaps and uncertainty

### 7.1 Entity resolution
People, vehicles (VIN/registration), addresses, vendors and policies are resolved with deterministic keys first and fuzzy matching second (name and address similarity, Jaro-Winkler, embeddings). Merges below the confidence threshold become `PendingMerge` tasks for a human.

### 7.2 Issue taxonomy
| Issue type | Example detection rule | Default severity |
|---|---|---|
| `Contradiction.temporal` | Photo EXIF time is earlier than the reported loss time | High |
| `Contradiction.spatial` | Photo GPS is more than 5 km from the reported loss location | High |
| `Contradiction.quantum` | Estimate lists parts with no photo-evidenced damage | Medium |
| `Contradiction.narrative` | Witness A says "raining" but weather data or Witness B says "dry" | Medium |
| `Contradiction.cross_system` | Claims Core and FNOL hold different policy numbers | High |
| `Gap.missing_required` | No police report for a theft claim above a threshold | Per config |
| `Gap.low_confidence` | Invoice total OCR confidence 0.61 | Low |
| `Stale` | Repair estimate older than 30 days while parts prices have since been updated; policy snapshot older than the latest endorsement | Medium |
| `Duplicate` | Same invoice number from the same vendor on two claims | High (fraud *indicator*, not a decision) |
| `Anomaly` | Image shows editing-software metadata | Medium (indicator only) |

The rule library is declarative (YAML/DSL), versioned and unit-tested. LLM checks add to the rules but do not replace them, and each LLM finding needs at least two cited evidence spans.

### 7.3 Making uncertainty explicit
- Each canonical value shows **all candidate values** with sources, confidence and an explanation of which one is preferred (if any).
- Case-level **confidence bands** (Well-supported / Contested / Insufficient) are shown for each key dimension: occurrence, timing, cause, quantum, parties and coverage facts.
- A **"What we don't know"** panel is always visible and lists open gaps and unresolved contradictions.

---

## 8. Competing hypotheses

- A `Hypothesis` is a structured explanation, e.g. *H1: rear-end collision at a junction as reported*, *H2: damage pre-existed the reported loss*, *H3: two separate incidents*.
- Sources: templates per claim type plus LLM-generated candidates. A human must **accept** a hypothesis into the active set, and every hypothesis is labelled with its origin.
- An **evidence matrix** shows, for each (evidence, hypothesis) pair, `supports | weakens | neutral | changes` with a weight and rationale. This follows Analysis of Competing Hypotheses (ACH) practice.
- **Diagnosticity**: evidence that discriminates between hypotheses is highlighted, and the NBA engine uses it to prioritise evidence requests.
- When new evidence arrives, the **change log for each hypothesis** shows "support moved from Moderate to Weak because of EVV-0042 (revised expert report)".
- The system never labels a hypothesis "fraud". Fraud **indicators** are listed separately, and only SIU can record a fraud determination as a `HumanDecision`.

---

## 9. Next-Best-Action (NBA) engine

### 9.1 Candidate generation
Candidates come from: open issues (each issue type maps to remediation actions), hypothesis diagnosticity, workflow-stage expectations, deadlines and SLA timers, and dependency unblocking.

Action catalogue (examples): `request_evidence(type, from_party)`, `order_expert_inspection`, `run_analysis(image_forensics|weather_lookup|parts_pricing)`, `verify_policy_status`, `schedule_witness_followup`, `escalate_to_siu_review`, `notify_party`, `assign_task`.

### 9.2 Ranking
```
score(a) = w1·EVI(a)            # expected value of information: hypothesis entropy reduction
         + w2·DeadlineUrgency(a) # time to regulatory/SLA deadline, criticality
         + w3·Unblocking(a)      # # downstream tasks/decisions it unblocks
         + w4·IssueSeverity(a)   # severity of issues it addresses
         − w5·Cost(a)            # monetary + cycle-time + customer friction
         − w6·Redundancy(a)      # similar request already in flight / recently fulfilled
```
- **Hard constraints** are applied before scoring: the actor has authority (policy check), dependencies are satisfied, the action has not already been executed or is not pending (idempotency), the party's contact limits are respected (no customer is harassed), and regulatory restrictions hold.
- **Output**: the top N actions, each with an *explanation* ("addresses C-12 temporal contradiction; discriminates H1 vs H2; deadline in 3 days"), expected outcome, cost and required approval tier.
- Weights are configurable per line of business. Every ranking is logged with its feature values so that the decision can be audited and tuned offline.

### 9.3 Execution path
`Proposed` → (policy decides `auto_allowed` | `needs_approval(tier)` | `forbidden`) → `Approved` → `Executing` → `Succeeded | Failed | Compensated`.

---

## 10. Workflow orchestration, idempotency and partial-failure recovery

### 10.1 Temporal workflows
- **`ClaimCaseWorkflow`** (one per claim, long-running for weeks or months): holds stage, deadlines and timers, and waits on signals (new evidence, approvals, human decisions).
- **Child workflows**: `EvidenceRequestWorkflow` (send → remind → escalate → expire), `ExpertInspectionWorkflow`, `ReEvaluationWorkflow`, `ActionExecutionWorkflow`.
- Durable timers handle SLA reminders and regulatory deadlines, such as acknowledging within X days.
- Activities have explicit **timeouts** (start-to-close, heartbeat), **retry policies** (exponential backoff with jitter, max attempts) and **non-retryable error types** (validation, authorization).

### 10.2 Exactly-once external effects
- Each action gets a deterministic **idempotency key**: `hash(case_id, action_type, target, semantic_params, request_generation)`.
- The **Action Gateway** stores `(key → status, external_ref, response)`. Repeated calls return the stored result.
- **Transactional outbox**: the state change and the outbox row are committed in one database transaction, and a relay publishes to Kafka. Consumers are idempotent (inbox table with processed message IDs).
- **Duplicate-request prevention**: before proposing `request_evidence`, the NBA engine checks for open or recently fulfilled requests with the same semantic key.
- Mock payment and settlement endpoints are **human-gated only**. The gateway refuses any call that lacks a valid `HumanDecision` reference and approval chain.

### 10.3 Sagas and compensation
Example: *Order expert inspection* = reserve expert slot → create task in expert panel → notify claimant.
If the notification fails after the slot is reserved, retry it. If retries run out, run compensation (release slot or flag for a human), and record `PartialFailure` with the exact step status on the case. The workspace shows a **"Needs attention"** banner with a resume button that continues from the last good step.

### 10.4 Resilience patterns
Circuit breakers on each external connector, bulkheads (separate worker pools per connector), dead-letter queues with a replay UI, poison-message quarantine, and graceful degradation. If the vision model is down, photos are ingested and marked `analysis_pending` and the case continues.

---

## 11. Targeted re-evaluation on material change

- Keep a **dependency DAG**: `EvidenceVersion → Extraction → Assertion → (TimelineEvent | Issue | HypothesisLink | NBA ranking | Draft summary)`.
- When an `EvidenceVersion` is added, superseded or retracted:
  1. Compute the **impact set** by traversing downstream nodes.
  2. Classify **materiality** with configurable rules, e.g. change in quantum > 10%, a change in loss date, a new party, or a change to policy in-force status.
  3. Mark affected nodes `stale` immediately (visible in the UI), then run `ReEvaluationWorkflow` on that subgraph only.
  4. If a **HumanDecision** depended on changed evidence, the decision is not altered. The system raises `DecisionReviewRequired`, notifies the decision owner and shows the diff.
- Each re-evaluation writes a `ReEvaluationRecord` (trigger, impact set, before/after) for audit.

---

## 12. Action boundaries, approvals and human intervention

### 12.1 Configurable boundaries (policy-as-code)
```yaml
action: request_evidence
  auto_allowed_when: { party_type: [insured, claimant], prior_requests_last_7d: "< 2" }
  else: approval_tier: 1
action: order_expert_inspection
  approval_tier: { cost_lt_500: 1, cost_gte_500: 2 }
action: escalate_to_siu_review
  approval_tier: 1   # referral for review; not a fraud decision
action: decision.*            # coverage, liability, settlement, fraud
  automation: forbidden
  required_role_by_amount: { lt_10000: adjuster, lt_50000: senior_adjuster, gte_50000: claims_manager }
  segregation_of_duties: proposer != approver
```
Policies are versioned, peer-reviewed (dual control for changes), unit-tested and recorded in the audit trail with each evaluation, including the policy version and the inputs that led to allow or deny.

### 12.2 Approval UX
An approvals inbox shows the evidence summary, the AI rationale (labelled), cost, risk and the policy that requires approval. Each approval can be approved, rejected, or **modified and approved**, and a reason is mandatory for rejection or override. Approvals carry an expiry and re-check that the case state is unchanged before execution. Optimistic concurrency guards against stale approvals.

### 12.3 Human intervention
Users can pause automation on a case, override a canonical value (recorded as `USER_INPUT` with a reason), reject an inference, add a hypothesis, or reassign. All of these are events.

---

## 13. Audit trail and replay

- A **tamper-evident ledger** hash-chains each case's events. A periodic Merkle root is anchored to a WORM store or an external timestamping service.
- **Replay modes**:
  - *As-of view*: the full workspace rendered as it looked at time T.
  - *Diff view*: what changed between T1 and T2 and why (which event caused it).
  - *Decision reconstruction*: for any action or decision, show the evidence visible, inferences shown, NBA ranking, policy evaluation, approvers and the outcome.
- **Exports**: signed JSON plus a PDF case file for regulators or litigation.
- **Privacy**: PII fields are encrypted at field level, and crypto-shredding supports retention and erasure requests while the chain integrity is kept (hashes cover ciphertext).

---

## 14. AI component design and guardrails

| Component | Approach | Guardrails |
|---|---|---|
| Document extraction | Layout OCR plus LLM structured extraction | Schema validation, span verification, confidence thresholds |
| Image analysis | Vision model for damage parts and severity, pHash reuse, EXIF forensics | Outputs are inferences only; model card and version recorded |
| Narrative analysis | LLM event extraction, consistency checks | Mandatory citations, no uncited claims |
| Hypothesis generation | LLM proposes hypotheses from templates and case context | Human acceptance required; balanced generation (at least one benign explanation) |
| Case summary | LLM drafts a summary that keeps fact and inference separate | Each sentence is tagged with its epistemic type and sources; marked "AI draft" |
| NBA rationale | Template explanations built from scoring features (deterministic), optionally polished by an LLM | No new facts are introduced in the rationale |

- **Model gateway**: a single service for all model calls, with model allow-listing, PII redaction where possible, rate limits, timeouts, fallback models, cost tracking and full request/response logging (encrypted) for audit.
- **Evaluation harness**: gold-labelled synthetic cases. Metrics: extraction F1, contradiction detection precision/recall, hypothesis evidence-link accuracy and NBA top-3 hit rate. The suite runs in CI on every prompt or model change.
- **Bias and fairness**: protected attributes are excluded from scoring features, and the distribution of indicators is monitored by segment.

---

## 15. Investigator workspace (UI)

**Case view layout**
1. **Header**: claim summary, stage, deadlines countdown, confidence bands, a "What we don't know" counter and the automation-paused toggle.
2. **Timeline** (centre): multi-lane, interval-based, with conflict markers and an as-of slider.
3. **Evidence panel**: all items grouped by modality, with versions and supersession chain, duplicate clusters and a source viewer with highlighted spans and bounding boxes.
4. **Issues board**: contradictions, gaps, stale and duplicate items, with severity, status and owner.
5. **Hypotheses matrix**: an ACH grid with change history.
6. **Next-best actions**: a ranked list with rationale, cost, approval tier and one-click propose or execute.
7. **Activity and audit**: an event feed filterable by epistemic type and actor.

**Cross-case views**: work queue (prioritised by deadline and NBA urgency), approvals inbox, failed-actions and DLQ console (ops), and a policy configuration console (admin).

Accessibility targets WCAG 2.1 AA, and epistemic types are distinguished by icon and text as well as colour.

---

## 16. Non-functional design (production readiness)

### 16.1 Security
- OIDC SSO (Keycloak for the demo), MFA for approvers, short-lived JWTs, and mTLS between services (service mesh).
- OPA/Cedar authorization at the gateway and inside each service (defence in depth), plus row-level security in Postgres by tenant and case.
- Encryption: TLS 1.3 in transit; at rest, KMS-managed keys and field-level envelope encryption for PII.
- File safety: AV scan (ClamAV), content-type sniffing, sandboxed parsers and size limits.
- Secrets in Vault or a cloud secrets manager; no secrets in config.
- Supply chain: SBOM, dependency scanning, signed images (cosign) and SAST/DAST in CI.
- Threat model (STRIDE) covering prompt injection through documents. Documents are treated as data, the LLM has no tool access during extraction, and tool calls go only through the Action Gateway with a policy check.

### 16.2 Observability
- OpenTelemetry traces across API → workflow → activity → connector, with `case_id` and `correlation_id` on every span.
- Structured JSON logs (PII-redacted), Prometheus metrics and Grafana dashboards.
- SLOs: ingestion-to-extraction p95 < 2 min; re-evaluation after material change p95 < 60 s; API p95 < 300 ms; action gateway success ≥ 99.5% excluding external failure.
- Business metrics: open contradictions per case, time-to-resolve gaps, duplicate requests prevented, approval turnaround and AI inference acceptance rate.
- Alerts: DLQ growth, circuit-breaker open, workflow stuck past its SLA, and model error rate.

### 16.3 Resilience and data
- Stateless services that scale horizontally on Kubernetes (HPA), and a Temporal cluster with persistence.
- Postgres with PITR backups and a read replica; Kafka with replication factor 3; object store with versioning and object lock.
- RPO ≤ 5 min, RTO ≤ 1 h (documented runbook), and chaos tests (kill workers mid-saga, drop connector responses).

### 16.4 Deployment
- Docker images; Helm charts; Terraform for infrastructure; `docker compose` profile for a local one-command demo.
- CI/CD: lint → unit → contract tests → integration (Testcontainers) → AI eval suite → build/sign → deploy to staging → smoke → promote.
- Feature flags for new rules, models and policies, and canary rollout for model or prompt changes.

---

## 17. Integration patterns and mock systems

| Mock system | Interface | Simulated behaviours |
|---|---|---|
| Policy Admin System | REST | Policy lookup, endorsements, mid-term changes (late correction) |
| Claims Core | REST + webhooks | FNOL record; conflicting loss date; status updates |
| Repair Network | REST | Estimates, revised estimates, invoices; duplicate submission |
| Expert Panel | REST + async callback | Inspection booking, report delivery days later, report amendment |
| Communications Hub | REST | Send request or reminder to party; delivery receipts; bounces |
| Document Portal | Upload API | Claimant photos and video, resubmissions |
| Weather / Geo service | REST | Conditions at time and location (for narrative checks) |
| Payments | REST | **Human-gated only**; used to show refusal without a `HumanDecision` |

Every mock supports **fault injection** (latency, 5xx, timeouts, duplicate callbacks, out-of-order delivery) through headers or an admin API, which lets resilience be shown live. Connectors use an **anti-corruption layer** that maps external schemas to the canonical model, with **contract tests** (Pact) for each.

---

## 18. Synthetic data and demo scenarios

**Dataset**: about 25 synthetic claims (motor, home and commercial property) with generated forms, photos (stock or generated, with crafted EXIF), video metadata JSON, PDF invoices and estimates, expert reports, policy wordings and witness statements. A gold-label file gives expected contradictions, gaps and the best NBA for each case.

**Scripted hero scenario: motor collision, claim CLM-2026-0142**
1. **Claim received**: FNOL says rear-end collision on 3 Mar at 18:40 at Junction X.
2. **Evidence ingested**: 6 photos, dashcam video metadata, garage estimate, 2 witness statements and the policy.
3. **Events reconstructed**: the timeline shows 2 photos with EXIF from **1 Mar** (before the loss).
4. **Sources connected**: the vehicle is resolved across the estimate, photos and policy, and the witness is linked to the location.
5. **Contradictions surfaced**: temporal (EXIF), narrative (W1 "dry", W2 "raining", weather service says light rain), quantum (estimate includes a front bumper with no front damage in the photos).
6. **Gaps prioritised**: no dashcam footage itself, no police reference, and the policy endorsement is stale.
7. **Evidence requested**: the NBA engine ranks "request original dashcam footage" first (highest diagnosticity between H1 "as reported" and H2 "pre-existing damage"). It is auto-allowed and sent once, with an idempotency key.
8. **Late correction**: the garage sends a revised estimate without the front bumper. Supersession and targeted re-evaluation run; the quantum contradiction resolves and H2 support changes.
9. **Partial failure**: the expert booking succeeds but the claimant notification fails (injected). The saga retries, the case shows "Needs attention" and an ops user resumes it.
10. **Approval and human decision**: the senior adjuster reviews and records the liability decision as `HUMAN_DECISION`. An attempt to settle via the API without a decision is refused.
11. **Audit replay**: the auditor moves the as-of slider to before the revised estimate and sees the earlier state, the reasoning and what changed afterwards.

Additional edge cases: duplicate invoice across two claims, reused photo across claims (pHash), policy lapsed then reinstated (backdated endorsement), witness retraction, video with no GPS, OCR low-confidence invoice, out-of-order webhook delivery and a connector outage.

---

## 19. Technology stack (lean hackathon build)

| Layer | Choice | Why |
|---|---|---|
| Backend | **Python 3.12 + FastAPI** (one app, modular) and a worker from the same image | Fast to build; strong parsing and AI libraries |
| Database | **PostgreSQL 16**: events, read models, outbox, job queue, timers, full-text search | One store to run, back up and reason about |
| Files | Local volume, SHA-256 names, write-once | No object store to run |
| Policy | YAML rules + Python evaluator with tests | Policy-as-code without another server |
| Auth | JWT, seeded demo users and roles | Enough for role and authority checks in a demo |
| AI | Claude Haiku 5.5 for extraction; Claude Opus 5.5 (low effort) on demand; Anthropic Python SDK | Cheapest fast model for volume, strongest model only where it matters |
| Parsing | Pillow/exiftool, ffprobe, pdfplumber, imagehash; Tesseract only for scanned pages | Most facts need no model call |
| Frontend | **React + Vite + TypeScript**, built and served by the FastAPI app | One origin, no separate web server |
| Observability | Structured JSON logs, `prometheus_client` `/metrics` | Cheap and sufficient |
| Deploy | **Docker Compose** (app, worker, postgres); GitHub Actions for tests | Runs on one small VM or a laptop |

*Upgrade path:* the module boundaries match the services in section 3, so Kafka, Temporal, OPA and Kubernetes can replace their lean counterparts without changing the domain model.

---|---|---|
| Backend services | **Python (FastAPI)** for AI and extraction; **TypeScript (NestJS)** or Python for case and API | AI ecosystem plus typed APIs |
| Workflow | **Temporal** | Durable long-running workflows, timers, retries and sagas |
| Event bus | **Kafka** (Redpanda locally) | Durable, replayable events |
| Primary DB / event store | **PostgreSQL 16** (+ pgvector) | ACID, JSONB, RLS, bitemporal tables |
| Graph | Postgres recursive CTEs (MVP) or **Neo4j** (scale) | Evidence and dependency graph |
| Object storage | **S3 / MinIO** with object lock | WORM originals |
| Search | **OpenSearch** | Full-text across evidence |
| Policy | **OPA (Rego)** or **Cedar** | Policy-as-code, testable |
| AuthN | **Keycloak** (OIDC) | Enterprise SSO pattern |
| AI | Claude (LLM via model gateway), Tesseract/DocTR or cloud OCR, OpenCV + vision model, ExifTool, ffprobe | Multimodal extraction |
| Frontend | **React + TypeScript**, TanStack Query, vis-timeline/D3, Cytoscape.js (graph) | Rich investigative UI |
| Observability | OpenTelemetry, Prometheus, Grafana, Loki/Tempo | Full-stack tracing |
| Infra | Docker, Kubernetes, Helm, Terraform, GitHub Actions | Deployable product |

---

## 20. API surface (selected)

```
POST   /v1/cases                                  create from FNOL (idempotency-key header)
POST   /v1/cases/{id}/evidence                    upload/ingest (multipart; returns evidence_version_id)
GET    /v1/cases/{id}?as_of=…                     case view (bitemporal)
GET    /v1/cases/{id}/timeline
GET    /v1/cases/{id}/issues?type=contradiction
GET    /v1/cases/{id}/hypotheses                  with evidence matrix
GET    /v1/cases/{id}/next-actions                ranked, explained
POST   /v1/cases/{id}/actions                     propose (idempotency-key)
POST   /v1/approvals/{id}:approve | :reject
POST   /v1/cases/{id}/decisions                   human-only; role+authority enforced
POST   /v1/assertions/{id}:accept | :reject       adopt/reject AI inference
GET    /v1/cases/{id}/audit?from=…&to=…           event stream + diffs
GET    /v1/cases/{id}/audit/reconstruct/{event}   decision reconstruction
POST   /v1/webhooks/{connector}                   signed inbound callbacks
```
Events (Kafka topics): `evidence.received`, `extraction.completed`, `assertion.recorded`, `issue.raised|resolved`, `hypothesis.updated`, `action.proposed|approved|executed|failed`, `decision.recorded`, `reevaluation.completed`.

---

## 21. Testing strategy

| Level | Focus |
|---|---|
| Unit | Rules, scoring, policy (OPA tests), idempotency key derivation, bitemporal queries |
| Property-based | Replay determinism (replay(events) == projection); supersession invariants; no double-counting duplicates |
| Contract | Pact tests per connector and mock |
| Integration | Testcontainers (Postgres, Kafka, Temporal, MinIO) end-to-end journey |
| Resilience / chaos | Kill workers mid-saga, inject 5xx/timeouts, duplicate and out-of-order webhooks, and assert no duplicate external actions |
| AI evaluation | Gold-set metrics gate CI; regression on prompt or model change |
| Security | AuthZ matrix tests (every role × action), prompt-injection documents, file-upload fuzzing, DAST |
| E2E UI | Playwright scripted hero scenario |
| Audit | Hash-chain verification; as-of reconstruction matches the stored snapshot |

---

## 22. Delivery plan (milestones)

| Phase | Duration | Deliverables |
|---|---|---|
| **0. Foundations** | Week 1 | Repo, CI, docker-compose stack (app, worker, postgres), JWT auth, event store schema, domain model, synthetic data generator v1 |
| **1. Ingest and extract** | Weeks 2–3 | Ingestion service, WORM storage, dedupe, extractors for all 8 modalities, provenance, evidence viewer |
| **2. Reason** | Weeks 3–4 | Entity resolution, timeline (intervals), rule library, contradiction and gap detection, uncertainty UI |
| **3. Hypotheses and NBA** | Week 5 | Hypothesis matrix, NBA scoring and explanations, policy engine and action boundaries |
| **4. Orchestrate and act** | Week 6 | Temporal workflows, action gateway (idempotency, outbox, sagas), mocks with fault injection, approvals inbox |
| **5. Change and audit** | Week 7 | Dependency DAG and targeted re-evaluation, hash-chained audit, as-of replay, decision reconstruction |
| **6. Harden** | Week 8 | Observability dashboards, SLOs, security tests, chaos tests, AI eval gates, Helm/Terraform, runbooks, demo script |

*For a short hackathon window, compress this by doing Phases 0–2 on Day 1, 3–4 on Day 2 and 5–6 on Day 3. Keep scope to motor plus one property scenario, and use Postgres for the graph.*

---

## 23. Key risks and mitigations

| Risk | Mitigation |
|---|---|
| LLM hallucination presented as fact | Epistemic typing, mandatory span citations, post-validation, human adoption step |
| Over-automation crosses into decisions | `decision.*` forbidden for automation, enforced in the policy engine, the gateway and the UI; tested |
| Duplicate external actions under retries | Idempotency keys, outbox and inbox, gateway result cache, chaos tests |
| Stale conclusions after corrections | Dependency DAG, immediate stale marking, `DecisionReviewRequired` |
| Alert fatigue from too many issues | Severity calibration, materiality thresholds, grouping, NBA prioritisation |
| Prompt injection via uploaded documents | Documents treated as data, no tool use in the extraction context, output schema validation |
| Replay cost on long cases | Snapshots, projection caching, partitioning by case |
| Biased fraud indicators | Exclude protected attributes, monitor by segment, indicators are never decisions |

---

## 24. Success criteria (demo and evaluation)

- The 7-step journey runs end-to-end on synthetic data, with no hard-coded happy path. NBA output changes as state changes.
- Each displayed fact or inference can be traced to its source span in at most 2 clicks.
- Late and corrected evidence triggers targeted re-evaluation, with a visible before/after diff.
- Injected partial failures recover with **zero duplicate external actions**, shown by the gateway log.
- An automated settlement or fraud decision attempt is refused and audited.
- An auditor can reconstruct "what the system knew, why it acted and what changed afterwards" for any action.

---

## 25. As-built implementation notes (`feature` branch)

This section records where the running hackathon implementation extends or refines the baseline profile in Section 1.4:

| Area | Implemented design |
|---|---|
| **Search & RAG** | **ChromaDB** persistent vector store (`/data/files/chroma` inside the Docker `files` volume) + **BM25** (`rank-bm25`) hybrid search (meaning leads with a hosted embedding model; fused by RRF with the built-in vectors). Supports both offline 384-d hashing embeddings (`EMBEDDINGS=local`) and hosted vectors (`EMBEDDINGS=openai`, verified live with **Gemini `gemini-embedding-001`**, 3072-d). Separate collections per embedding kind prevent dimension mixing. |
| **LLM extraction** | Supports `AI_MODE=mock` (regex), `claude` (`claude-haiku-5-5`), and `openai` (OpenAI or any OpenAI-compatible gateway via `OPENAI_BASE_URL`, verified with **Gemini `gemini-3.5-flash-lite`**). Explicit `AI_TIMEOUT_S` (default `60s`) with retries, exact quote verification, controlled vocabulary normalization, and `ai_cache`. |
| **Agent orchestration** | **6-node LangGraph** pipeline reordered to `evidence → contradiction → gap → hypotheses → policy → next_action` so `policy_agent` reuses upstream findings in a single pass instead of recomputing rules twice. Optional PostgreSQL checkpointing plus `app.agents.prune_checkpoints(older_than_days=30)`. |
| **Persistence & concurrency** | `append_event` locks the parent `Case` row (`FOR UPDATE` on PostgreSQL) to prevent `seq` races under concurrent writes. `ActionIndex` maps `action_id → case_id` directly to avoid scanning `action.proposed` events. |
| **Security & observability** | `APP_ENV=production` rejects the default dev `JWT_SECRET` and disables passwordless `/auth/token` unless `ALLOW_DEMO_AUTH=true`. HTTP middleware propagates/generates `X-Request-ID` and emits structured JSON request logs alongside `/metrics` and `/health`. |
| **Dual UIs** | **React 19 + Vite (`:8000`)** is the primary workspace with a 1-click persona switcher, 7-step journey bar, inline late-evidence walkthrough strip, and `4. Policy & AI` tab. **Streamlit (`:8501`)** is an optional companion dashboard sharing the same API, hardened for consistent light-mode contrast and including the ChromaDB chunk/vector inspector. |
| **Docker Compose** | 4 services (`db`, `app`, `worker`, `dashboard`) forwarding `AI_MODE`, `AI_TIMEOUT_S`, `EMBEDDINGS`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, and `OPENAI_EMBED_MODEL`. |
| **Verification** | Verified with `29 passed` in `pytest`, live Docker smoke tests, and interactive browser checks on both `:8000` and `:8501` against `CLM-2026-0881` (`policy_wording.pdf` Clause `2.1` hit, intact SHA-256 hash chain). |
