# AeroTrace Lab

**Ask the regulations, give tasks to an agent, and measure whether the answers can be trusted.**

| Page | What it does |
| --- | --- |
| Ask | Shows each stage live: search, ranking, writing, checking. Removed sentences stay visible. Follow-up questions work. One tick shows the same model without the checks |
| Agent | Plans its steps, uses four read-only tools, and writes a report. A researcher approves it before others see it |
| Regulations | Reader with a map of what each change affects |
| Documents | Private PDF files. The uploader chooses who reads them, and Ask searches only what you may read |
| Traceability | From the rule to the requirement, its component, its test and its anomalies. Shows what is not tested, and proposes missing links |
| Research | Question sets, experiments run anywhere, statistical comparison, blind human review |

![Home page](docs/home.png)

![Ask: an answer, a removed sentence and the same model without checks. Texts by a stand-in model, for illustration](docs/ask.png)

*Illustration: a stand-in model wrote these sentences on purpose, one of them wrong, to show the checks.*

![Comparing two runs](docs/compare.png)

## Start on your computer

Python 3.11 or later, and Node 22 to build the web interface once. From the project's main folder:

```bash
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -e . -e ./lab/server
cd lab/web && npm ci && npm run build && cd ../..     # not needed if lab/web/dist is there
python scripts/fetch_models.py         # search models, 180 MB
aerotrace-lab migrate
aerotrace-lab create-owner you@example.org --name "Your name"
aerotrace-lab load-example you@example.org     # optional: 263 questions, 4 finished experiments
aerotrace-lab load-documents you@example.org   # optional: two invented PDF files, to try private documents
aerotrace-lab serve
```

For written answers and the agent, connect a language model first: see [ops/README.md](../ops/README.md), section 1.

Open http://127.0.0.1:8080. `create-owner` asks for the password; there is no default one.

## Bring your own results

1. **New experiment**: choose the questions, name the model, list the systems.
2. Run AeroTrace: `python eval/run_answers.py test`.
3. Drop the file from `eval/results/` on the experiment page.

To send results from a notebook, the Lab must be online with HTTPS. Create an API token, save it as a Kaggle secret, then use `push_results.py`.

Other programs can write this open format. Leave out `correct` and the server scores the answer with the key facts:

```json
{"format": "aerotrace-results/1", "model": "Qwen/Qwen3-4B",
 "systems": [{"system": "my_rag", "items": [
   {"question": "A000", "answered": true, "answer": "...", "latency_ms": 850,
    "claims": [{"text": "...", "citation": "§ 25.631", "kept": true, "reason": ""}]}]}]}
```

The page **Report** gives a version to print or save as PDF, and **Download all answers** a CSV file.

## Put it online

Needs a server with Docker and a domain name that points to it.

```bash
cd lab/deploy && cp .env.example .env      # fill in the three values
docker compose up -d --build
docker compose exec app aerotrace-lab create-owner you@example.org --name "Your name"
docker compose exec db pg_dump -U lab lab > backup.sql      # schedule this
```

## Develop

```bash
pip install -e "lab/server[dev]" && cd lab/server && pytest
cd lab/web && npm ci && npm run dev        # http://localhost:5173, with the server running
```

Locked out? `aerotrace-lab reset-password EMAIL` and `aerotrace-lab disable-two-factor EMAIL`.

More: [architecture](docs/architecture.md), [security](docs/security.md).
