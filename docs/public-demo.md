# Put a public demo online

`PUBLIC_DEMO=1` makes the app safe enough to put on the internet as a demo. Do not put it online without that setting: the demo sign-in has no
passwords, and every role can read every claim.

## What changes in this mode

| | Public demo |
|---|---|
| Who sees what | Each visitor sees only the claims they loaded. Anything else is "not found" |
| Files | Only the made-up sample files. No uploads, and no claims of their own |
| AI use | 15 questions and 3 investigations for each visitor, and `AI_DAILY_CALLS` for everyone together |
| Size | 10 claims for each visitor, 500 in all, and requests up to 64 KB |
| Turned off | Failure drills, metrics, API docs, real email |
| New endpoints | Off until somebody adds them to the list in `app/public_demo.py` |
| Starting afresh | `scripts/public_demo.py` keeps everything in a temporary folder and deletes it every 24 hours |

The app refuses to start in this mode with the default secret, with real email, or without its limits.

Try it on your own computer (no API key needed):

```
python scripts/public_demo.py
```

Then open http://localhost:7860. Set `AI_MODE`, `OPENAI_BASE_URL`, `OPENAI_MODEL` and `OPENAI_API_KEY` first for live AI.

## Hugging Face Spaces

Docker Spaces need a [PRO account](https://huggingface.co/pricing). The free CPU hardware is enough.

1. Make a **new Gemini key only for this demo**, in its own Google project, so that visitors cannot use up the key you work with.
2. On Hugging Face choose **New Space**, then **Docker** and **Blank**, with **CPU basic** hardware.
3. In the Space's **Settings**, under **Variables and secrets**, add a **secret** named `OPENAI_API_KEY` with that key. Without it the demo still runs, with the chat off.
4. Upload the two files from [`deploy/huggingface`](../deploy/huggingface): `Dockerfile` and `README.md`.
5. When it says **Running**, open it, load the sample case and ask a question.

The Space builds the `master` branch. To update it, choose **Factory rebuild** in its settings. To keep it on one version, set `CLAIMLENS_REF` in the
`Dockerfile` to a full commit id. To take it offline, choose **Pause**.

## What it does not protect against

- Somebody can sign out and start again as a new visitor. `AI_DAILY_CALLS` still limits the total, but one person could use it up for the day.
  It is counted from the last start, so a restart counts from zero: the limit on the key itself is the real one.
- One person could also fill the 500 claims. Restart the Space to clear them.
- What visitors type is sent to the AI provider. The page warns them.
- It is one process with SQLite, which suits a demo and not heavy traffic.
