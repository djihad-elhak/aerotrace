# How good is the model of the offline mode?

149 questions of the final test, 89 with an answer and 60 without. The live system, 2 processor cores, no GPU.

| Model | Correct, as written | Correct, after the checks | False answers, as written | False answers, after the checks |
| --- | --- | --- | --- | --- |
| Qwen3-0.6B, inside this machine | 22% [15, 31] | 18% [10, 27] | 7% (4 of 60) | 0 of 60 |
| Qwen3-8B, on Kaggle (scored afterwards) | see [FINAL_TEST.md](FINAL_TEST.md) | 90% | see FINAL_TEST.md | 7% (4 of 60) |

Half of the answers of the small model took less than 9 seconds.

**The small model is not good enough for real use.** Since it may refuse, it refuses most questions that have an answer. It shows that the chain works with no connection, on a machine without a GPU. In that case the site still shows the closest passage.

**For real work, use a larger model** inside the same network. Qwen3-8B is the one that the final test measured.

- "0 of 60" does not mean "never". With 60 questions, the true rate may be as high as 6% (Wilson interval).
- These questions were used to design the corrected version. They compare models and prove nothing about new questions.

`python eval/run_offline.py` measures any other model.
