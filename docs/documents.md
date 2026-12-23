# Reading messy documents

Written by `python scripts/measure_documents.py --save after`. No AI is used, so anyone can repeat it for free.

Sixteen invented documents, each as an original PDF, an office scan, a phone photo, a fax and a chat app picture. The right answers were
written before the reader was changed. Eight documents were used to improve it (practice). The other eight were only scored (held out).
**Quote the held-out numbers:** the practice ones show what happens on layouts the reader was fixed for.

## Held-out documents: layouts the reader was not fixed for

| | Before | After |
|---|---|---|
| Values read correctly | 42% (80 of 190) | 64% (122 of 190) |
| Not found | 55% (104 of 190) | 32% (61 of 190) |
| of those, with no warning | 16% (30 of 190) | 12% (22 of 190) when first scored, 3% (6 of 190) with an alert added because of it |
| Wrong, and marked for a person to check | 3% (6 of 190) | 4% (7 of 190) |
| **Wrong, and nobody told** | 0% (0 of 190) | 0% (0 of 190) |
| Bills that do not add up, noticed | 5 of 5 | 5 of 5 |
| False alarms on bills that do add up | 1 of 15 | 1 of 15 |

## Practice documents

| | Before | After |
|---|---|---|
| Values read correctly | 36% (73 of 200) | 96% (193 of 200) |
| Not found | 52% (104 of 200) | 2% (4 of 200) |
| of those, with no warning | 26% (52 of 200) | 2% (3 of 200) |
| Wrong, and marked for a person to check | 11% (22 of 200) | 2% (3 of 200) |
| **Wrong, and nobody told** | 0% (1 of 200) | 0% (0 of 200) |
| Bills that do not add up, noticed | 5 of 5 | 5 of 5 |
| False alarms on bills that do add up | 6 of 15 | 1 of 15 |

## Held-out documents by how they arrived

| | Before | After |
|---|---|---|
| Original PDF | 45% (17 of 38) | 66% (25 of 38) |
| Office scan | 42% (16 of 38) | 66% (25 of 38) |
| Phone photo | 42% (16 of 38) | 66% (25 of 38) |
| Fax | 39% (15 of 38) | 58% (22 of 38) |
| Chat app picture | 42% (16 of 38) | 66% (25 of 38) |

## Held-out documents: every value not read from the original PDF

- **Small estimate in whole pounds**: estimate number missing. No warning was given.
- **Two page invoice carried forward**: invoice total missing; invoice line sum wrong (read as 3840.0); invoice number missing.
- **Police web printout**: police incident date missing; police incident time missing.
- **Certificate of motor insurance**: policy policy number missing; policy start missing; policy end missing; policy vehicle registration missing.
- **Assessor letter**: expert inspection date missing; expert pre existing parts missing; expert consistent with loss missing.

## Limits

- The documents are invented and the damage is made by a program. Handwriting, folds, stamps and thumbs in the picture are not covered.
- One author wrote the documents and the reader, and knew the held-out layouts while improving it. No wording was added because a held-out
  document uses it, but documents from real senders are a stronger test.
- The five versions of a document share a layout, so 190 held-out values are 38 different ones, each read five ways.
- The reader was frozen before the held-out set was scored. One change came after, because of what that showed: an engineer's report with no
  clear answer on earlier damage is now flagged. It changes which gaps are warned about, not any value read,
  so the lower "no warning" figure is not a held-out result.
- Code review later led to stricter rules on dates, reference numbers and unclear expert answers. Checking those showed the date a web page
  was printed being taken for the date of the crash on a held-out document, so web addresses and table rows are no longer read as sentences.
  Held-out values read: 123 when first scored, 122 now.
- "With no warning" means a detail the app did not find and did not mention. A warning on the file counts as telling a person.
- With an AI provider set, the AI also looks for needed details the labels miss, and a person confirms them. That is not measured here.
