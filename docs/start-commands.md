# Which start command do I use?

Run these in PowerShell, in the project folder. On macOS or Linux, use `python3 start.py` in place of `.\start.cmd`; the options are the same.

## Quick choice

| I want to... | Command |
|---|---|
| Run the normal demo with live AI | `.\start.cmd` |
| Set up a new laptop before the event | `.\start.cmd --prepare` |
| Continue with the claims from last time | `.\start.cmd --keep` |
| Run without internet, a key or AI quota | `.\start.cmd --offline` |
| Show the second dashboard, with the RAG chunks and vectors | `.\start.cmd --streamlit` |
| Show the judges that attacks are blocked | `.\start.cmd --security` |
| Start without opening a browser | `.\start.cmd --no-browser` |
| See all the options | `.\start.cmd --help` |

To stop the app, press **Ctrl+C** in its window. Closing the browser does not stop it.

## What each one does

| Command | Live AI | Data | Good to know |
|---|---|---|---|
| `.\start.cmd` | Yes, if `.env` has a working provider | New and empty | Press **Load sample case** to begin, or load a claim under **Problem claims** |
| `--prepare` | No | None | Installs the packages, builds the web UI, then stops. It does not start the app |
| `--keep` | Yes, if `.env` has a working provider | The last run's | Sign in again. If there is no earlier run, it starts empty |
| `--offline` | No | New and empty | Rules still find the contradictions. The chat, the AI investigator and AI photo reading are off |
| `--streamlit` | Yes, if `.env` has a working provider | New and empty | Starts both dashboards. Open the Streamlit address it prints |
| `--security` | No | Temporary | Prints each attack and what stopped it, then ends. It does not touch your claims |

Live AI needs a `.env` file. Git does not copy it, so make one on each laptop (see [AI cost controls](../README.md#ai-cost-controls)).

## Using options together

| I want to... | Command |
|---|---|
| Both dashboards, with the claims from last time | `.\start.cmd --keep --streamlit` |
| Both dashboards, without AI | `.\start.cmd --offline --streamlit` |

`--prepare` and `--security` do their job and stop, so use each one alone.

Avoid `--keep --offline` after a live run. Offline search uses different vectors, so it finds nothing in the old claims until you press
**Rebuild index** in the Streamlit dashboard.

## On the day of the hackathon

1. **The day before, while online:** `.\start.cmd --prepare`
2. **Rehearse:** `.\start.cmd`. Answers for the sample files are saved, so later runs on this laptop use fewer AI calls.
3. **For the judges:** `.\start.cmd`, or `.\start.cmd --streamlit` if you want to show the chunks.
4. **If the internet or the AI fails:** press Ctrl+C, then `.\start.cmd --offline`

## Read what it prints

| Message | Meaning |
|---|---|
| `AI mode: live, <model>` | The key works and live AI is on |
| `AI mode: offline` | No AI. The lines above it say why |
| `No AI provider is set in .env` | `.env` is missing, or has no `AI_MODE` |
| `WARNING: the AI provider did not work` | A wrong key, no internet or no quota left. The app still starts, without AI |
| `Note: the embedding model did not work` | The chat is live, but search uses the simpler built-in vectors |
| `Port 8000 is in use` | Another program has it. Use the address printed below it |
| `ClaimLens needs Python 3.11, 3.12 or 3.13` | Install one of these versions, then run it again |
| `the web UI is not built and npm is missing` | Install Node.js 22 or later, then run it again |

Every start makes a new folder in `data/demo/`, with that run's claims, ChromaDB index and `server.log`. You can delete old folders when
the app is stopped. Keep `data/demo/ai-cache`: it holds the saved AI answers.

## Not part of start.cmd

| I want to... | Command |
|---|---|
| Build the chunks after adding a knowledge document | `python scripts/build_knowledge.py` |
| Run everything in Docker with PostgreSQL | `docker compose up --build` |
