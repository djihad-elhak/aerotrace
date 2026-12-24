# AeroTrace

**Ask airworthiness regulations a question and get an answer you can check, or a clear refusal. Change a requirement and see what else it affects.**

An agent does tasks that take several steps, and a person approves its report. AeroTrace indexes 1,369 sections of the US airworthiness rules (14 CFR parts 1, 21 to 45). It can run offline on a laptop CPU.

![Change impact of § 25.1309(b)](docs/img/impact.png)

**Paper:** [AeroTrace: verifiable question answering and change impact analysis for airworthiness regulations](paper/main.pdf) (7 pages). `python paper/figures.py` redraws its result figures from `eval/results`.

## What it does

| Function | How | Output |
| --- | --- | --- |
| Question answering | Hybrid search, reranking, local LLM, claim checks | Claims with paragraph citations and the official wording |
| Refusal | The model may return no claim, and unsupported claims are deleted | "No checked answer", with the closest passage for information |
| Private documents | Access rights applied before the search, page citations, no text sent outside the network by default | Answers from your PDF files, for the people you choose |
| Traceability | Links read from the documents, missing ones suggested for a person to confirm | A graph with failed, untested and unlinked items |
| Offline mode | Model inside the cluster, network closed, escape test | Works with no connection to the outside |
| Agent | LangGraph state machine: search, read, impact and compare tools, at most 6 steps, one retry | A report whose sentences are checked, saved only after approval |
| Change impact | Paragraph-level reference graph plus text similarity | Requirements and test sheets to look at |
| Version comparison | Paragraph diff | Changed text, with changed numbers flagged |

## Results

### Final test

149 new questions, frozen before the run: 89 answerable, 60 unanswerable with realistic traps. Qwen3-8B, 95% bootstrap intervals.

| System | Correct | False answers |
| --- | --- | --- |
| Plain RAG, told that it may refuse | 93% [88, 98] | **8% [2, 17]** |
| AeroTrace as designed | 93% [88, 98] | 28% [17, 40] |
| AeroTrace, corrected (scored afterwards) | 90% | 7% |

**The first design did not beat plain RAG.** It showed the closest passage when no sentence passed its checks, and its prompt did not allow the model to refuse. The code now has both corrections, but their score comes from the same saved outputs, so it is a hint and not a proof. Full analysis: [eval/FINAL_TEST.md](eval/FINAL_TEST.md).

### First test, on easier questions

56 answerable and 20 unanswerable questions, never used to tune anything. Brackets: 95% bootstrap interval.

| System | Correct, 0.6B | Correct, 4B | Correct, Qwen3-8B | False answers, 8B |
| --- | --- | --- | --- | --- |
| LLM alone | 4% | 16% | 27% [16, 38] | 75% |
| Plain RAG | 75% | 82% | **93% [86, 98]** | 35% [15, 60] |
| Best passage only, no LLM | 70% | 70% | 70% [57, 80] | 0% |
| **AeroTrace** | 79% | 80% | 88% [79, 95] | **0%** |

- **Do not quote the 0%.** The final test shows that it does not hold on harder questions, and that plain RAG improves a lot when its prompt allows it to refuse.
- **The 0.6B and 4B models are not a fair comparison for false answers.** Their output format forced at least one claim, so plain RAG could not refuse (100% and 95%). Qwen3-8B was free to refuse.
- **No aviation expert has reviewed the questions.**

### Change impact

| Change impact, share of true links in the top 10 | Links hidden from the system | Sections really amended together |
| --- | --- | --- |
| Closest section numbers | 30% | 36% |
| Embeddings | 33% | 45% |
| Learned model, 6 features | 49% | 50% |
| **Text similarity, same part first (used)** | **54%** | **52%** |
| Same, explicit citations first (full tool) | not applicable | **54%** |

"Really amended together" covers 188 FAA amendments. Tracking paragraphs instead of whole sections removes 28% of the items to review.

### Agent

24 tasks, scored by code: does the result rest on the right paragraphs? This does not judge the quality of the sentences. Only the smallest model has been measured.

| Qwen3-0.6B | Impact | Compare | Find | Several rules | Outside the regulations | Total |
| --- | --- | --- | --- | --- | --- | --- |
| Tasks passed | 5 of 6 | 2 of 6 | 3 of 6 | 0 of 2 | 4 of 4 | **14 of 24** |

It often fills in a tool wrongly, for example two citations in one field. Run `python eval/run_agent.py` with your own model before you trust the agent.

## Running it in production

Azure, monitoring, MLflow, Airflow, Kubernetes and Spark: see [ops/README.md](ops/README.md), with what was tested and what was not.

## The website

[AeroTrace Lab](lab/README.md) puts all of this online: **Ask** shows an answer being searched, written and checked, next to the same model without the checks. **Agent** shows each step and waits for approval. The research side holds question sets, experiments, statistical comparison and blind human review.

## Quick start

Python 3.10 or later.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev,mcp,agent]"
python scripts/fetch_models.py                         # 180 MB, checksums verified
aerotrace impact "25.1309(b)"
aerotrace serve                                        # http://127.0.0.1:8000
```

The first start computes embeddings (a few minutes on a CPU), then caches them.

Without a language model, AeroTrace shows the best passage word for word. To generate answers, choose one:

```bash
# a) small model inside the process (needs a C++ compiler)
pip install -e ".[llm]" && python scripts/fetch_models.py --llm
# b) any OpenAI-compatible server on your network (vLLM, Ollama)
export AEROTRACE_LLM_URL=http://localhost:11434/v1 AEROTRACE_LLM_MODEL=qwen3:8b
```

Other entry points: `aerotrace ask "..."`, `aerotrace agent "..."`, `aerotrace diff old.txt new.txt`, `aerotrace-mcp` (tools for AI agents), `docker compose up`.

## Try another model on a free GPU

Import `notebooks/aerotrace_kaggle.ipynb` in Kaggle, choose a GPU, turn Internet on, and press Run All. The file already holds the code and the regulations.

## Reproduce the numbers

```bash
pytest
python eval/calibrate.py             # refusal threshold, development questions
python eval/run_retrieval.py test
python eval/run_impact.py
python eval/run_answers.py test      # needs the language model
python eval/run_agent.py             # needs the language model
```

## Limits

- **Not a compliance tool.** Always check the official text.
- **Appendices are missing** from the source corpus, for example the flammability tests of Appendix F to part 25.
- **An answer can be grounded and still off target.** Generated answers often also contain a claim from another section: 15 of 38 with Qwen3-0.6B, 24 of 49 with Qwen3-4B. This is why the cited official wording is always shown.
- The questions were drafted by an AI assistant from randomly sampled passages. A domain expert should review them.
- Amended-together sections are searched in today's text, which already includes the amendments. Results on a future change may be lower.
- The test sheets are invented, for demonstration only.
- The root `Dockerfile` has not been built. The Lab's Docker deployment, the CI and the Kaggle notebook have been run on GitHub's machines; the notebook has not been run on Kaggle itself.

## Data and licences

Regulation text: public domain, from [this mirror](https://github.com/xerj-org/corpus-ecfr-title-14) of the official bulk file, amended to 24 July 2026. Models: all-MiniLM-L6-v2, ms-marco-MiniLM-L-6-v2 and Qwen3-0.6B, all Apache 2.0. Code: MIT.

Design decisions: [docs/architecture.md](docs/architecture.md)
