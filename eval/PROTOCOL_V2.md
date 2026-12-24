# Rules for the second test, fixed on 23 December 2026

Written before any model has answered `questions_v2.jsonl`. Nothing below may change after the first run.

1. **Questions.** Only those kept or corrected in the human review. Their list is frozen before the run.
2. **Models.** Qwen3-0.6B, 4B and 8B, all run the same way (Transformers, 16-bit, no forced JSON), so all three are free to return no claim.
3. **Systems.** LLM alone; plain RAG, *told* it may return no claim; best passage only; AeroTrace with rule A; AeroTrace with rule B.
   - Rule A (current): refuse when the best passage scores below 0.25.
   - Rule B: answer if at least one claim survives the checks; otherwise show the best passage if it scores 0.25 or more; otherwise refuse.
4. **Main comparisons, with Qwen3-8B.** Rule B against rule A, and rule A (current) against plain RAG. Two measures: correct answers, and answers to impossible questions.
5. **Statistics.** 95% intervals, exact McNemar test for paired differences, Holm correction over the four main tests.
6. **Adopting rule B.** Only if it gains correct answers and answers no more than 2 additional impossible questions out of 60.
7. **No tuning.** Thresholds stay at 0.25 and 0.6, prompts are frozen before the run, and every result is reported, good or bad.

## Changes made on 23 December 2026, before any run

- **Review.** 149 questions are kept: 9 were corrected and 1 removed (B064, too vague to score). The reviewer was the AI that wrote them, not a person. This is a weakness, and must be stated with the results.
- **Frozen list.** `questions_v2.jsonl`, SHA-256 `ead5d3b00ee7b2af5ad507c3869547b609c2e0f5eabf1635bc71db4916d52a56`.
- **Only Qwen3-8B is run.** The question is which refusal rule to use and how AeroTrace compares with a fair plain RAG. The smaller models do not help answer it.
- **"LLM alone" is not run again.** The first test already showed it is unreliable.
- **What was seen before the run.** Search and the threshold need no language model, so they were measured while testing the notebook: 80 of 89 correct passages, and 17 of 60 impossible questions above the threshold (8 "the rules do not set this", 4 appendix, 2 other US rules, 2 guidance, 1 product). No Qwen3-8B output on these questions has been seen.
- **Rule C is added because of that:** answer only if at least one checked claim survives. On the first test it would have lost 3 correct answers out of 49. It replaces rule A if it gives fewer false answers (corrected p < 0.05) and loses at most 5 correct answers out of 89. Otherwise the test of rule B in point 6 applies.
- **Six tests** instead of four, with Holm's correction over the six: C, B against A, and A against plain RAG, each on correct and on false answers. This replaces points 4 and 5.
- **Thresholds and prompts do not change**, whatever the numbers above suggest.
