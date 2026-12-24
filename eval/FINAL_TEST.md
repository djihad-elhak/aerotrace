# Final test: what happened

149 new questions, frozen before the run ([rules](PROTOCOL_V2.md)). Qwen3-8B on Kaggle, 24 December 2026.

| System | Correct (of 89) | False answers (of 60) |
| --- | --- | --- |
| Plain RAG, told that it may refuse | 83 (93%) | 5 (8%) |
| AeroTrace, rule A (threshold) | 82 (92%) | 16 (27%) |
| AeroTrace, rule B | 83 (93%) | 17 (28%) |
| AeroTrace, rule C (only checked claims) | 81 (91%) | 7 (12%) |
| Best passage, no model | 80 (90%) | 16 (27%) |

## Result

**AeroTrace did not beat plain RAG.** Rule A gave more false answers than plain RAG: 12 questions worse, 1 better, p = 0.02 after Holm's correction. Correct answers do not differ. The first test (0% against 35%) was misleading: its impossible questions were easy, and plain RAG was not told that it may refuse.

**The fixed rules chose rule B**, because rule C missed the limit (corrected p = 0.059, limit 0.05). Rule B gains one correct answer and one false answer. That is no real improvement.

## Why it failed

- **Showing the closest passage.** When no claim survived, AeroTrace showed the best passage, and the test counts that as an answer. This explains 10 of the 17 false answers of rule B.
- **No permission to refuse.** The prompt of AeroTrace asked for one to three claims. The prompt of plain RAG also said that it may return none.

## What the system does now

Not rule B. Following it would keep a design that this test shows to be worse than plain RAG. The live system has both corrections:

1. The model may return no claim.
2. The closest passage is labelled "No checked answer", never shown as an answer.

`python eval/score_final.py` scores this version on the outputs saved during the test: **80 of 89 correct (90%), 4 of 60 false answers (7%)**.

## Limits

- The corrected version was designed after seeing these questions. Its score is a hint, not a proof. It needs new questions.
- 4 against 5 false answers is no evidence that the claim checks help. Compared with plain RAG they also lose 3 correct answers. What they add for certain is a visible reason for each deleted sentence.
- An AI wrote and reviewed the questions. No aviation expert has checked them.
- One model, one run.
