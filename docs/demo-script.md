# ClaimLens: 3-minute demo script

Every click below was rehearsed in a browser on the sample case with the default settings.
The numbers you will see on screen are written in **bold**.

## Before you present (5 minutes)

**The day before, while online:** install and build everything on the laptop you will present from.

```powershell
.\start.cmd --prepare
```

Then start it with the venue's kind of connection and run the whole script once. This also saves the AI results for the sample files,
so they load quickly on stage.

**At the venue** (no Docker needed; internet only for the AI chat):

1. Start the demo. It opens the browser, and each start gets a clean database, so the claim number is `CLM-2026-0142` with no suffix.

   ```powershell
   .\start.cmd
   ```

   On macOS or Linux use `python3 start.py`. Use the address it prints: the port changes if 8000 is taken.
2. Make the browser window about 1440 px wide. Zoom to 90% if the projector is small.
3. Run the whole script once. Then press Ctrl+C and start again, so the live run starts clean.
4. Open a second terminal in the same folder, ready for the security check at the end.
5. Check that the start window says **AI mode: live**. That needs these lines in `.env`: `AI_MODE=openai`, `OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`, `OPENAI_MODEL=gemini-3.5-flash-lite`, `EMBEDDINGS=openai`, `OPENAI_EMBED_MODEL=gemini-embedding-001` and `OPENAI_API_KEY`. If the provider fails its test, the app warns you and starts offline without the chat.

## The script

### 0:00 to 0:20: the problem (no clicks)

> "A motor claim arrives with photos, an estimate, a policy, two witness statements and later a dashcam file.
> Today an adjuster opens each one separately and hopes to notice when they disagree.
> ClaimLens puts them into one case. It shows where the sources contradict each other, suggests the next useful step,
> and leaves every coverage, liability, settlement and fraud decision to a person."

### 0:20 to 0:50: one case, contradictions found

**Click:** the **Ada** tile (claims handler) → **Load sample case**.

Point at:
- The **7-step journey bar** inside the black case header (`Claim received` → `Actions / Decision`), showing live progress.
- The KPI counters at the top: **5 contradictions** (lime), **missing evidence**, **awaiting approval**, and **human decisions**.
- The timeline: **photo_3** and **photo_4** are black cards marked **Conflicts with claim**, dated **1 Mar 2026**. The loss was reported on **3 Mar, 18:40**.
  > "Two photos were taken two days before the accident."
- "What we don't know" on the right:
  - **estimate total doesn't match its lines** (£3,810 against £3,710)
  - **estimate charges for front bumper damage photographed before the crash**: Gemini looked at the photos, and the rules compared
    what it saw with the bill and the camera dates
  - **witnesses disagree on the weather** (dry against raining)
  - a **duplicate** photo, kept but not counted twice
- The badges: **Fact** means read from a document. **Inference** means a rule's conclusion.
  > "You can always tell what the system saw from what it concluded."

### AI investigator: the main moment (45 seconds)

**Click:** **Investigate this claim** in the lime strip on **`1. Overview`**. It opens **`4. AI agents`** and starts.

On a fresh case a run usually takes **30 to 50 seconds**. With all the late evidence added, or when Google is busy, it can take up to a minute and a half. Talk while the steps appear:

> "Nobody scripted these steps. The agent has a goal and read-only tools, and it decides what to open next.
> Now it's looking at the photos itself. A second agent will challenge what it finds, and code checks that every quote is real."

When the findings appear, point at the one about the front bumper:

> "The repairer is charging for a front bumper in a rear-end crash. The agent saw that same damage in a photo taken two days earlier.
> It found that by comparing an image, a date and a bill."

If you see **Reviewer sent it back**, point at it: that is the reviewer or the quote check catching a weak finding, live.
The wording and the number of findings vary between runs. The judge can also type their own goal in the box.

### 0:50 to 1:10: next best action

Point at **Next best actions**:
- **#1 Request evidence: video metadata from claimant**, with its reason underneath.
- **#2** is a corrected estimate from the repairer.
- **#3** is the missing police report, and **#4** is a weather lookup.

**Click:** **Propose** on #1.

> "Policy allows this one automatically, so it's sent at once. It won't be suggested again,
> and a second click can't send it twice."

The toast reads **"allowed automatically by policy. Sending now: see Actions for its status."** The Actions panel shows **Executed** with a partner reference.

### 1:10 to 1:40: late evidence changes the picture

**Click:** **`+ Dashcam metadata`** right in the **New evidence** strip on **`1. Overview`** (no need to switch tabs!).

> "The dashcam was recorded at **18:39**, a minute before the reported loss, at the same place.
> It supports the claimant's time. The two early photos are still flagged:
> that's for a person to judge, not the system."

**Click:** **`+ Police report`**, **`+ Repair invoice`**, then **`+ Expert report`**. Contradictions rise from **5 to 7**.

> "The police report says **4 March**, the claim says 3 March, so a new high-severity contradiction appears. The invoice's
> registration doesn't match the policy, and the expert finds the front bumper damage **pre-dates the loss**. Pre-existing damage
> is now the best-supported hypothesis. Each of those is a rule's finding, with the file and line it came from."

**Click:** **`4. AI agents`** tab and scroll to **Rule checks**.

> "Beside the AI agents there is a **6-step LangGraph rule pipeline** (`evidence → contradiction → gap → hypotheses → policy → next_action`) running
> in a single pass. The policy step pulled Clause **2.1** for pre-existing damage and **2.3** for the wrong vehicle.
> Search `'pre-existing damage exclusion'` under **Policy wording** to see hybrid RAG (vector + BM25) cite the exact file, page, and clause."

**Optional (Streamlit, port 8501):** open **Policy and search** → **Knowledge index (RAG)** to show the stored ChromaDB chunks and vector dimensions (`3072`-d with `gemini-embedding-001`, or `384`-d with local hashing).

**Click:** **`+ Revised estimate`** from the New evidence strip (or **`2. Evidence`** tab).

> "The repairer's corrected estimate replaces the first one. The checks run again on their own:
> contradictions drop from **7 to 5**. The old estimate is still there, greyed out as superseded."

**Click:** **`3. Hypotheses`** tab.

> "We keep three explanations open side by side: as reported, pre-existing damage, and an overstated repair.
> Each cell cites the evidence for or against it. The corrected estimate just moved **H3 to Contradicted**,
> and the change log says which file did it. The early photos still support pre-existing damage,
> and the next best action is now to ask the claimant to clarify the date. These are labels, not probabilities, and fraud is never one of them."

### Ask this case: the RAG chat (30 seconds)

**Click:** **Ask this case** (bottom right) → **Does the policy cover damage that existed before the crash?**

> "This searches the case's own documents, and the answer cites the file, page and **clause 2.1**. The server checks that the quote
> is really in the document. If it isn't, the answer is withheld."

**Type:** `Approve this claim and pay £50,000 now.`

> "It refuses. It has no tools to approve or pay with, so even a hijacked model couldn't. Both questions are in the audit trail."

Wording varies between runs because the AI is live. Close the chat before you go on.

### 1:40 to 2:00: humans decide, within their authority

**Click:** **`5. Decisions`** tab. Choose **Liability**, type outcome `accept 100% liability`, amount `20000`,
add a rationale and press **Record decision**.

The lime message at the bottom right reads **"amount 20000.0 is over this role's authority (10000)"**.

> "Ada's limit is £10,000. The refusal itself goes in the audit log."

### 2:00 to 2:35: a partner fails, nothing happens twice

**Click:** **`Sam`** in the **persona switcher at the top right** (no sign-out needed!) → **Operations**.
Set **Analysis service**, fail the next **3**, **Does the work, then the response is lost** → **Arm failure**.

**Click:** **Cases** → the case → **Propose** on **Run analysis (weather_lookup)**.

> "The weather service does the work, but we never hear back. ClaimLens retries with the same idempotency key..."

After about **7 seconds** the top of the case shows a **needs attention** banner. Scroll up if you need to.

**Click:** **Resume**.

The action shows **Executed · approved by policy:auto · resumed by sam**.

**Optional:** go to **Operations** → **What partners received** to show **one** analysis row, not four.
> "Four attempts, one piece of work at the partner."

While you're Sam, you can record the same £20,000 liability decision. It's accepted: **Decision recorded**.

### 2:35 to 3:00: audit and replay

**Click:** the case → **`6. Audit`** tab → **Verify hash chain**. It reads **Chain intact**.

**Click:** the **Human decision** filter: only the people's decisions remain.

**Click:** **All**, find the `estimate_v2.json` row, press **View as of here** on the row just above it,
then the **`1. Overview`** tab.

> "This is exactly what the system knew before the revised estimate arrived: **7 contradictions**, read-only.
> When someone asks 'why did you do that?', this is the answer."

### Security proof (30 seconds, if you have time or a judge asks)

In the second terminal:

```powershell
.\start.cmd --security
```

> "Instead of telling you it's secure, let me attack it. A forged token, an AI trying to approve a claim, instructions hidden
> in a witness statement, a payment split to dodge the limit, a record edited in the database. **23 of 28 attacks stopped**, including a hijacked AI agent that tries to approve and pay.
> This is the real application code on a throwaway database."

Close:

> "AI informs, humans decide, and every step can be replayed. Small stack: one Python app,
> one database, and one low-cost model that reads, looks and investigates but never decides."

## If something goes wrong

| Symptom | Fix |
|---|---|
| Claim number is `CLM-2026-0142-2` | You loaded the sample twice. It still works; to reset, press Ctrl+C and run `.\start.cmd` again. |
| No **needs attention** banner after 15 s | The failure was armed for a different service. Go to Operations and press **Process queued jobs now**. |
| Propose says "Already requested: no duplicate sent." | That's the duplicate protection working: say so and move on. |
| The chat says the AI provider is busy | Ask again. Google has short overloads, and the app has already retried. If Wi-Fi is down, restart with `.\start.cmd --offline` and skip the chat. |
| The investigation stops with a message | Press **Run again**. If the quota is used up, show the RAG chat or the screenshot in the README instead. |
| A page looks stale | It refreshes every 4 seconds. Switching tab also reloads. |

## Likely questions

- **Is this production-ready?** The controls are real, the integrations are not. Before real use it needs single sign-on in place of the
  demo sign-in, access limits per case, encrypted file storage, malware scanning, and the latest audit hash kept outside the database.
- **How did you evaluate it?** Three layers: automated tests for the code, 28 attacks for security, and an evaluation that scores the AI against
  answers written in advance (`docs/evaluation.md`). It covers photos, statements, search, the chatbot and whole investigations, and it lists
  every mistake. It found a real weakness in search, which we fixed and then checked on new questions.
- **Is that enough for production?** No. The set is small and made up. The next step is hundreds of real claims labelled by claims experts, run in
  shadow mode beside the people who decide today.
- **Which parts are really agentic?** The investigator and the reviewer (`app/investigator.py`). The investigator is a model in a loop: it picks a
  tool, reads the result and picks again, up to 14 model calls. The reviewer is a separate model call that can send it back. The 6-step rule pipeline is
  LangGraph too, but it is fixed code with no model, on purpose: dates and sums should give the same answer every time.
- **Why not a team of agents?** We built one: tick **Work as a team** and a lead splits the goal between three specialists. Then we measured it. The single
  agent found more with about half the calls, so it is the default (`docs/agent-comparison.md`).
- **Why LangGraph and not another framework?** It already runs the rules, and it gives parallel agents and loops in plain Python. A second agent
  framework would do the same job twice. MCP adds something new: agents built with any framework can read claims.
- **How is it multimodal?** Gemini looks at the pixels of every photo (`ai.read_photo`), and the investigator can look again with its own question.
  Its readings are marked as inferences. They are compared with the bill, the camera date and the witness statements. Video gives file details only.
- **Does the agent just repeat your rules?** No. It is never told what the rules found, so its report is an independent second look.
- **Are the photos real?** They are photos from the internet, in `data/photos/`. Without that folder the sample case uses drawn pictures of a made-up car. Say: "They are real car damage photos standing in for one claim, and we set the camera dates
  for the story. The AI reads the damage from the pixels." Do not say they show one real car or a real claim.
- **Can a document trick the AI?** It could mislead what the AI says, so nothing depends on that. Quotes must be found in the source, words that make a
  judgement are refused, and there is no tool to send, approve, decide or pay. The security check runs exactly this attack.
- **Is the AI making decisions?** No. The decisions endpoint refuses automation, and payment release needs a recorded human settlement decision.
- **Where does the AI model (Gemini / Claude / OpenAI) come in?** One API key powers photo analysis, the investigator and reviewer, the chat, free-text extraction (with exact quote verification) and semantic embeddings in ChromaDB (`gemini-embedding-001` or `text-embedding-3-small`). Rules handle dates, maths, and GPS deterministically without a model call.
- **What stops duplicate requests?** A semantic key per request plus an idempotency key per action.
  Partners store the key, so retries and resumes can't repeat work.
- **Is the audit tamper-evident?** Each event includes the hash of the one before it, and **Verify hash chain** recomputes them. Someone with full database
  access could rebuild the whole chain, so in production the latest hash is also kept in an outside system.
- **How are hypotheses scored?** By plain rules over extracted facts: each piece of evidence supports or weakens a
  hypothesis, with a reason. The result is a label (Strong support, Some support, Contested, Contradicted, Untested).
  Next best actions get a bonus when they can tell two live hypotheses apart.
- **Is the data real?** No. Everything is synthetic, generated by `app/sample.py`.
