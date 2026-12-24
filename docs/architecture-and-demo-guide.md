# ClaimLens — Architecture & Demo Guide

A plain-English guide you can use to explain **what ClaimLens is**, **how it works under the hood**, and **how to present it to judges or users**.

---

## 1. One-Minute Pitch

> "When an insurance claim arrives, evidence is scattered across photos, estimates, invoices, police reports, expert reports, policy PDFs, and witness statements. Documents arrive late, get corrected, or contradict each other.
>
> **ClaimLens** pulls everything into **one auditable, time-aware case**. It extracts facts, flags contradictions and gaps, weighs competing hypotheses, cites exact policy clauses, recommends the next best action, and runs approved actions exactly once — while keeping **coverage, liability, settlement, and fraud decisions strictly human-owned**."

**Core tagline:** *AI informs. Humans decide.*

---

## 2. System Architecture

```mermaid
flowchart TB
    subgraph UI["Two Thin Clients (Same API)"]
        R["React 19 Web UI (:8000)\n1. Overview · 2. Evidence · 3. Hypotheses\n4. AI agents · 5. Decisions · 6. Audit"]
        S["Streamlit Dashboard (:8501)\nEvent Map · Hypotheses · RAG Vector Inspector"]
    end

    subgraph API["FastAPI Backend (:8000)"]
        AUTH["RBAC / JWT Auth\n(Ada, Sam, Sia, Otto, svc-nba)"]
        POL["Policy-as-Code (policy.yaml)\nAuto limits · Approval tiers · Four-eyes rule"]
        SVC["Shared Services\nEvidence intake · Actions · Decisions · Replay"]
    end

    subgraph STORE["Durable State"]
        PG["PostgreSQL 16 (Docker) / SQLite\nHash-chained Event Log · Job Queue · ActionIndex\nAction Execution Ledger · AI Cache · Checkpoints"]
        FS["Content-Addressed Files (SHA-256)\nImmutable originals + versions"]
        CHR["ChromaDB Vector Store\n/data/files/chroma (3072-d Gemini or 384-d local)"]
    end

    subgraph WORKER["Background Worker"]
        EXT["Extractors (Rules First)\nEXIF/GPS/pHash · OpenCV · PyMuPDF · JSON"]
        AI["LLM Free-Text Extraction\nGemini 2.5 Flash / Claude / OpenAI / Mock\n(Exact quote verification + vocab norm)"]
        RAG["Hybrid RAG Search\nChromaDB Vector + BM25 + Rerank"]
        LG["6-Node LangGraph Pipeline (Single Pass)\nevidence → contradiction → gap →\nhypotheses → policy → next_action"]
        GW["Idempotent Action Gateway\nRetries + Backoff + Needs Attention"]
    end

    R --> API
    S --> API
    AUTH --> SVC
    POL --> SVC
    SVC --> PG
    SVC --> FS
    PG --> WORKER
    EXT --> PG
    AI --> PG
    EXT --> RAG
    RAG --> CHR
    LG --> RAG
    LG --> PG
    GW --> PG
```

---

## 3. How the Pipeline Works (Step by Step)

1. **Evidence arrives (`POST /cases/{id}/evidence`)**
   - File is saved once by **SHA-256 hash** (immutable — never overwritten).
   - Corrections point to the old version via `supersedes`. Exact duplicates are linked and never counted twice.
   - An `evidence.received` event is appended to the hash-chained log, and an `extract` job is queued.
2. **Deterministic-first extraction (`app/extractors.py` & `app/ai.py`)**
   - Photos (EXIF timestamps, GPS, perceptual hash), video (OpenCV frame stats), PDF forms (labelled lines + page numbers), and JSON documents are parsed **with zero LLM calls**.
   - Free-text witness statements go to **Gemini (`gemini-3.5-flash-lite`)** (or Claude / OpenAI / mock regex). Every returned fact must include an **exact quote copied verbatim from the source text** — invented or uncited facts are automatically dropped.
   - Results are cached in `ai_cache` by `(file hash, prompt version, model)`.
3. **Clause-aware chunking & Hybrid RAG (`app/rag.py`)**
   - Text is split by page markers and policy clause numbers (`Section 1`, `2.1`, etc.).
   - Chunks are embedded with **Gemini `gemini-embedding-001` (3072-d)** (or local 384-d hashing offline) and stored in ChromaDB collections isolated by embedding type.
   - Search combines **vector similarity + BM25 keyword matching**, into one score. With a real embedding model, meaning leads and shared words add a bonus; with the built-in vectors the two are fused by rank (RRF).
4. **6-Node LangGraph Investigation Engine (`app/agents.py`)**
   - Runs automatically after every extraction in a single pass:
     `evidence → contradiction → gap → hypotheses → policy → next_action`
   - These six steps are fixed rules with no AI model. The model-driven agents (investigator, reviewer, and the optional photo, document and timeline specialists) are in `app/investigator.py`.
   - Agents are **advisers only** — they record `AI_INFERENCE` events and cannot approve actions or make claim decisions.
5. **Policy-as-Code & Exactly-Once Execution (`app/policy.yaml`, `app/worker.py`)**
   - Policy checks every proposed action: `auto`, `needs_approval` (Tier 1 or Tier 2), or `forbidden`.
   - Enforces the **four-eyes rule** (you cannot approve your own proposal) and blocks `payment.release` without a recorded human settlement decision.
   - The gateway records an `idempotency_key` before calling any partner system. If a partner times out after accepting (`lost_response`), retries and **Resume** reuse the same key so work happens **at most once**.
6. **Hash-Chained Audit & Time-Travel Replay (`app/events.py`, `app/projection.py`)**
   - Every event links to the SHA-256 hash of the previous event and carries one of 5 epistemic types: `RECORDED_FACT`, `AI_INFERENCE`, `USER_INPUT`, `AUTOMATED_ACTION`, `HUMAN_DECISION`.
   - Current case state is a **pure fold** of the event log — dragging the Time-Travel slider replays exactly what the system knew at any past event.

---

## 4. The Demo Personas (Who Does What)

| Persona | Role | Can Approve | Decision Authority | Demo Use |
|---|---|---|---|---|
| **Ada** | Claims handler | Tier 1 | Up to **£10,000** | Opens case, uploads evidence, proposes actions, hits £20k authority refusal. |
| **Sam** | Senior adjuster | Tier 1 & Tier 2 | Up to **£50,000** | Approves Ada's proposals, runs failure drill (`lost_response` + Resume), records £20k decision. |
| **Sia** | SIU investigator | Tier 1 | **Fraud** (no limit) | Only role allowed to record a fraud decision. |
| **Otto** | Auditor | None | Read-only | Replays case history and verifies SHA-256 hash chain. |
| `svc-nba` | Service | None | **Forbidden** | Shows automation can propose actions but can never decide. |

*(Use the **1-click persona switcher** at the top right of the React UI, or in the Streamlit sidebar, to switch roles instantly during the demo.)*

---

## 5. Talking Points for the Live Demo

| Moment | What to Show | What to Say |
|---|---|---|
| **Problem** | Login → **Ada** → Case Overview | "Claims evidence is scattered and contradictory. ClaimLens builds one case where every claim links to its source." |
| **Journey & Contradictions** | 7-step journey bar + KPI tiles + Timeline | "It tracks where we are in the 7-step journey, shows open contradictions, and separates **Fact** from **Inference**." |
| **Late Evidence** | Click `+ Police report`, `+ Expert report`, `+ Revised estimate` | "When new or corrected files arrive, affected checks re-run automatically. Old files stay greyed out as `superseded` — nothing is lost." |
| **Hypotheses** | **`3. Hypotheses`** tab | "We keep 3 explanations open side by side with qualitative support labels and citations — never a hidden fraud score." |
| **Policy & RAG** | **`4. AI agents`** tab → search `"pre-existing damage exclusion"` | "One Gemini key powers free-text extraction and 3072-d vector search. Hybrid RAG cites exact file, page, and **Clause 2.1**." |
| **Human Authority** | **`5. Decisions`** tab → Ada tries £20,000 | "Over-limit decisions are refused with `403`, and even the refusal is written to the hash-chained audit log." |
| **Partial Failure** | Switch to **Sam** → Operations → arm `lost_response` → Resume | "Even when a partner drops its reply 3 times, **Resume** reuses the same idempotency key — zero duplicate actions." |
| **Audit & Replay** | **`6. Audit`** tab → **Verify hash chain** → **View as of here** | "Every event is SHA-256 chained. One click proves integrity and replays exactly what the system knew before any change." |

---

## 6. Quick Answers to Likely Questions

- **Is AI making insurance decisions?** No. `decision.*` is blocked for automation in `policy.yaml`, `auth.py`, and the payment gateway itself.
- **How do you stop LLM hallucinations?** Deterministic parsers run first; free-text LLM facts are dropped if their quote isn't verbatim in the document; values are normalized to a fixed vocabulary.
- **Why only one Gemini API key?** It works for both chat completions (`gemini-3.5-flash-lite`) and embeddings (`gemini-embedding-001`) via Google's OpenAI-compatible endpoint (`OPENAI_BASE_URL`).
- **How does it scale to production?** Docker Compose runs 4 isolated containers (`db`, `app`, `worker`, `dashboard`), Postgres uses `FOR UPDATE` row locking for event sequences and `SKIP LOCKED` for workers, `ActionIndex` provides O(1) action lookup, `X-Request-ID` traces every request, and `APP_ENV=production` rejects default dev secrets and disables demo token issuance.
