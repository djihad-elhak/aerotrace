# Architecture and design decisions

```mermaid
flowchart LR
  A[Section files] --> B[Hierarchy parser]
  B --> C[3,654 chunks]
  B --> G[Reference graph<br/>1,914 citations]
  Q[Question] --> R[Product routing<br/>abbreviations]
  R --> S[BM25 + embeddings<br/>rank fusion]
  C --> S
  S --> X[Cross-encoder]
  X -->|below threshold| N[Refusal]
  X --> L[Local LLM<br/>JSON schema]
  L --> V[Claim checks]
  V -->|kept| O[Claims + official text]
  V -->|none kept| E[Official text only]
  D[Changed paragraph] --> G
  G --> I[Direct, indirect,<br/>similar, test sheets]
```

## Decisions

| Decision | Reason | Evidence or trade-off |
| --- | --- | --- |
| Split on the legal hierarchy, not on length | A citation must point to one paragraph | Parent text is repeated in each chunk for context |
| Route by product type | The same subject exists for airplanes, helicopters and engines | Test paragraph hit@1: 0.59 to 0.68 |
| Combine BM25 and embeddings | Exact terms and paraphrases fail in different ways | Test paragraph hit@5: 0.84 each, 0.91 combined |
| Cross-encoder on 30 candidates | Its score is comparable between questions, so it can drive refusal | About 1.5 s per question on 2 CPU cores |
| Refuse on a threshold, not on the LLM's opinion | When allowed to return nothing, the 0.6B model did so for 21 of 28 answerable questions | Threshold 0.25, set on development questions |
| JSON schema with an enumerated source | The model cannot invent a citation | Some formats crash the parser: see the comment in `pipeline.py` |
| Check numbers with rules, not another LLM | Repeatable and explainable | Misses errors in meaning |
| Check that a claim answers the question | "4 pounds" was real but belonged to another case | Rejected 77 of 134 test claims, together with the other checks |
| Simple similarity for hidden links | It beat a learned model on hidden links by 5 points (interval 2 to 9) | Kept in `eval/` for comparison |

## The agent

```mermaid
flowchart LR
  T[Task] --> D{Model chooses<br/>the next step}
  D -->|search, read, impact, compare| A[Tool, read-only] --> D
  D -->|finish, or 6 steps| W[Model writes claims<br/>from numbered evidence]
  W --> K[Checks 1 to 5]
  K -->|all removed, first time| W
  K --> R[Report] --> H[A person approves]
```

| Decision | Reason |
| --- | --- |
| LangGraph, with code around each model decision | The path stays visible, limited and testable with a scripted model |
| Exact work is done by code: affected rules, differences in numbers | The model cannot forget or invent a line |
| JSON actions, not the tool-calling format of one provider | Works with any OpenAI-compatible server and with a local model |
| Check 6, relevance, is not applied | A task has several parts, and a claim answers only one of them. A report can hold a true sentence that does not matter |
| Approval belongs to the website, not to the graph | It can come hours later, from another person, after a restart |

## Claim checks, in order

1. The source exists.
2. The sentence is complete.
3. Every number appears in the cited passage.
4. At least 60% of the content words appear in it.
5. No negation is added.
6. The claim, read with its section title, is relevant to the question.

If no claim survives, the user sees the regulation itself.

## Evaluation protocol

- Passages were drawn at random by part, and a question was then written for each one.
- A script checks that every key fact is in the source and is **not** given away by the question.
- 28 answerable and 10 unanswerable questions served for development, 56 and 20 for the final test.
- The Qwen3-4B run used the same frozen code and prompts, on three GitHub machines. Its hypothesis was written before scoring.
- After the first test run, one display fault was fixed (the official text shown was not always the cited one). The saved model outputs were rescored, not regenerated.
- "Correct" means that all key facts appear in the answer. It does not penalise an extra claim. With no claim from another section allowed, 21 of 38 generated answers are correct with Qwen3-0.6B and 23 of 49 with Qwen3-4B.

## Next steps

1. Raise the 256-token answer limit, check it on the development questions, then measure on new test questions.
2. Have an aeronautical engineer review the questions.
3. Add the appendices and EASA CS-25.
4. Test change impact on text that predates the amendment.
