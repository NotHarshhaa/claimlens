# One agent or a team?

We built a team of agents, measured it against the single investigator, and kept the single one as the default.

Live runs on 24 December 2026 with `gemini-3.5-flash-lite`, one at a time. The claims are the synthetic sample claim, and the same claim with five
late documents added. "Found" counts planted problems, judged by reading the findings: two in the small claim (front bumper damage photographed
before the crash but billed; witnesses who disagree on the weather) and four in the larger one (those two, a different registration, and a
different accident date in the police report).

| Claim | Agents | Runs | Found | Average time | Average AI calls | Average tokens |
|---|---|---|---|---|---|---|
| Small | One | 3 | 6 of 6 | 10.0 s | 9.3 | 16,526 |
| Small | Team, first version | 3 | 5 of 6 | 15.8 s | 16.7 | 27,788 |
| Small | Team, after rewriting the lead's instructions | 2 | 3 of 4 | 14.7 s | 14.5 | 22,196 |
| Larger | One | 2 | 6 of 8 | 29.3 s | 9.5 | 19,404 |
| Larger | Team, after rewriting | 2 | 5 of 8 | 29.5 s | 16.0 | 28,144 |

The team did find one thing the single agent missed in both runs: the different date in the police report.

The reviewer also let two weak team findings through. One said the repair estimate shows the wrong registration, when only the invoice does. The other
took rust in a photo as a sign that the rear damage was old. Quotes being real does not make a conclusion right, so a person still has to check it.

## Limits

- Two or three runs each is too few to be sure. Runs of the same setup took from 8 to 39 seconds, and one team run includes up to 6 seconds of waiting
  for the provider's rate limit.
- One claim, one small model. A stronger model or much larger claims could change the result.
