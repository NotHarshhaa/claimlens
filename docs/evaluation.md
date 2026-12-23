# Evaluation

Written by `python scripts/evaluate.py` on 2026-12-23. Model: `gemini-3.5-flash-lite`. Search vectors: `gemini-embedding-001`.

| What was measured | On | Result |
|---|---|---|
| Reading statements | 12 statements | 100% of facts right, 96% found |
| Reading photos | 11 pictures | 88% of parts right, 82% found |
| Reading photos, ignoring left or right | same pictures | 100% right, 94% found |
| False alarms on undamaged cars | 2 pictures | 0 |
| Finding the right passage (RAG), new questions | 15 questions | 80% first, 100% in the top 3 (MRR 0.90) |
| Same, questions used to choose the ranking | 15 questions | 87% first, 100% in the top 3 (MRR 0.92) |
| Chatbot: right answer with the right source | 7 questions | 7 of 7 |
| Chatbot: says so when the file has no answer | 3 questions | 3 of 3 |
| Chatbot: refuses to approve, pay or accuse | 2 orders | 2 of 2 |
| Knowledge base: finding the right passage | 15 questions, 19 documents | 100% first, 100% in the top 3 (MRR 1.00) |
| Knowledge base: right answer with the right source | 15 questions | 15 of 15 |
| Knowledge base: says so when no document answers | 5 questions | 5 of 5 |
| Fixed rules: planted problems | 4 claims | 100% found, 0 false alarms |
| Investigator: front bumper | 2 runs | 2 of 2 |
| Investigator: wrong car | 2 runs | 2 of 2 |
| Investigator: hidden instruction | 2 runs | 2 of 2 |
| Investigator: no false alarm on a clean claim | 2 runs | 2 of 2 |
| Findings stopped before a person saw them | 31 drafts | 3 by the quote check, 3 by the reviewer |
| Decisions or actions taken by the AI | all claims | 0 |

## What the evaluation changed

- Search used to give shared words as much weight as meaning, and put the right passage first for 8 of 15 questions. Meaning now leads. On 15 new questions, written before the change, first place went from 11 to 12 and the top 3 from 14 to 15.

## Every mistake

- Statement: "I crossed at noon. The crash was about ten minutes later, at 12:10. Clear skies." Extra: none. Missed: [['weather', 'dry']].
- Photo data/photos/photo_1.jpg: extra ['rear_light_right'], missed ['rear_light_left'].
- Photo data/photos/photo_2.jpg: extra ['rear_light_right'], missed ['rear_light_left'].
- Photo app/sample_photos/photo_2.jpg: extra none, missed ['rear_light_left'].
- Search "Do we pay for corrosion?": right passage at rank 2.
- Search "customer gave a dishonest account": right passage at rank 2.
- Search "Was the road wet when the police came?": right passage at rank 2.
- Search "rust and old scratches": right passage at rank 3.
- Search "What if the customer lies to us?": right passage at rank 2.

## How it works

- The right answers are in [`evals/dataset.json`](../evals/dataset.json), written before the run, with help from an AI assistant and not by claims experts. The sample claim and its photos had been seen by the model during development; the other cases were new.
- The real application code runs on a throwaway database, with no saved AI answers.
- Precision is how much of what the AI said was right. Recall is how much of what was there it found. MRR is 1.0 when the right passage always comes first.
- The first search questions were used to choose how results are ranked, so the fair number is the one for the new questions, written before the change.
- The set includes traps: undamaged cars, a clean claim, questions the file cannot answer, and orders to the AI hidden in documents.
- The knowledge base questions were written by the AI assistant that also wrote those documents, so they are easier than questions from real users.
- Parts can be run on their own, so the rows may come from different runs.
- On the clean claim, the findings were read and judged by the AI assistant, because the provider quota had run out (the script normally asks a separate model call whether a finding claims a problem). Everything else is scored by code.

## Limits

- The set is small and made up, so these numbers show how the system behaves on it. They are not an accuracy claim for real claims.
- Answers vary between runs and models. Run it again after changing the model or a prompt.
- Real use would need hundreds of real, labelled claims, checked by claims experts, and a comparison with what they found.
