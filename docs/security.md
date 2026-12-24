# Security and guardrails

What protects ClaimLens, layer by layer, and what it does not do yet. The AI guardrails are in `app/guardrails.py`.

```
 person ──► sign-in and role ──► limits (size, per minute) ──► API ──► policy ──► approval ──► gateway ──► partner
                                                                │
 claim file ──► type check ──► orders to an AI found, flagged ──┤
                                                                ▼
                                 personal details hidden ──► AI provider ──► quotes checked ──► judgements refused ──► person
                                                                │
                                              every step ──► hash-chained audit trail
```

The main idea: an AI can be fooled, so nothing important depends on it behaving. No AI has a tool to approve, decide, send or pay.

| Layer | Protection |
|---|---|
| People | Signed tokens, four roles, limits on authority, nobody approves their own proposal |
| Requests | Files up to 25 MB, other requests up to 1 MB, refused while they arrive. Per person each minute: 20 questions, 6 investigations, 120 files |
| Files in | Type and content checked. Text that gives orders to an AI is ignored, and the file is flagged on the claim, including invisible characters |
| Data out | Emails, phone, card, IBAN, sort code, account and National Insurance numbers become tokens before text goes to the AI provider, and are put back in the reply |
| AI answers | Quotes must be in the source. Accusations, and claims to have approved or paid, are withheld in the chat and the investigator |
| AI agents | Read-only tools, limited to one claim, with limits on steps and time |
| AI use | At most 1,000 calls a day |
| Money | A payment needs a human settlement decision, within its amount, and goes out once |
| Record | Every event is hash-chained, so a later change shows |
| Production | `APP_ENV=production` refuses the default secret and turns off the demo sign-in, the API docs, sample claims and failure drills |
| Containers | No root user, no extra privileges, only reachable from this computer by default |

The **Operations** page shows each AI guardrail and how often it stepped in. `python start.py --security` runs 28 attacks against the real code.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `MASK_PERSONAL_DATA` | `1` | `0` sends personal details to the AI provider as they are |
| `RATE_LIMIT` | `1` | `0` turns off the limits per minute |
| `AI_DAILY_CALLS` | `1000` | `0` means no daily limit. A free Gemini key may allow fewer |

## What it does not do

- **Names, addresses, number plates and policy numbers are sent to the AI provider.** The investigation compares them. Photos and their contents are sent as they are.
- The patterns for personal details are for UK formats, and find common ways of writing them, not all. The same goes for orders to an AI: writing inside
  a damage photo is not scanned.
- The limits and counts are kept in each process and start again when it restarts. Several servers would need a shared store such as Redis.
- `/metrics` needs no sign-in. It shows request and job counts, no claim data, so keep it on a private network.
- **Before real use:** single sign-on in place of the demo sign-in, access limits per case (today every role can read every claim), a log of who read
  what, encryption of stored files, malware scanning of uploads, and the latest audit hash kept in an outside system.
