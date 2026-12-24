# Architecture

```mermaid
flowchart LR
  B[Browser<br/>React, TypeScript] -->|HTTPS, session cookie| C[Caddy<br/>certificates]
  K[Your notebook<br/>runs the model] -->|HTTPS, API token| C
  C --> A[FastAPI]
  A --> D[(PostgreSQL)]
  A --> R[AeroTrace package<br/>search, checks, agent, reference graph]
  R -->|HTTPS, API key| L[Language model<br/>hosted or local]
```

One application, not microservices: a research team needs something it can run and understand.

| Part | Role |
| --- | --- |
| `deps.py` | Who is calling and what they may do. Every route passes here |
| `routers/` | HTTP layer |
| `importer.py` | Validates untrusted files and scores answers |
| `two_factor.py` | One-time codes, recovery codes |
| `stats.py` | Wilson intervals, paired bootstrap, exact McNemar test, Cohen's kappa |
| `regulations.py` | Search and change impact, reused from AeroTrace |
| `assistant.py` | Runs Ask and Agent, one event per step. Sent to the browser as one JSON object per line |
| `web/src/ui.tsx`, `styles.css` | Design system |

## Rules that protect the science

| Rule | Reason |
| --- | --- |
| The hypothesis is frozen when results arrive | No rewriting history |
| A question set is locked once an experiment uses it | Results stay comparable |
| Results are added once, never replaced | No silent second try |
| Every question must have an answer | No hidden failures |
| The question pack leaves out the answers | The model cannot see them |
| The model named in the file is stored and shown | A wrong file is noticed |
| Only runs on identical questions can be compared | Anything else is meaningless |
| Every share has its interval, every difference its test | A gap may be chance |
| Reviewers see neither the system nor the automatic score | No influence |

For AeroTrace's own evaluation files, the Lab trusts the scores in the file. For the open format, it scores answers itself.

## Private documents

PDF, then text per page (separate process), then passages, then one vector each, then the database. The PDF itself is not kept.

1. **A passage never crosses a page**, so a citation such as "Brake specification, p. 2" is exact. A requirement with an identifier (SYS-BRK-002) is a passage of its own.
2. **Rights first.** `library.readable` adds the rights to the database query. The index is then built from permitted passages only, and kept in memory under the exact set of documents.
3. **Same method as the regulations**: words and meaning, fusion, careful reading, then the checks on each sentence.

**Why not search everything and hide the forbidden results?** We expected it to lose answers, and measured it with `eval/run_access.py` (84 questions, 1,369 sections playing the documents):

| The person may read | Right passage in the top 5, rights before | Hidden after | Passages left after hiding |
| --- | --- | --- | --- |
| 1% | 99% | 99% | 2.3 of 5 |
| 5% | 99% | 99% | 3.1 of 5 |
| 20% | 99% | 99% | 4.6 of 5 |
| 50% | 98% | 98% | 5.0 of 5 |

**The expectation was wrong: no difference in accuracy.** The reason to apply rights first is security. Forbidden text never enters the memory of the request, so a later mistake cannot show it.

**Size.** Building the index takes 0.4 s for 5,000 passages and 1.4 s for 20,000, once per set of documents (2 cores). Beyond that, use a vector index in PostgreSQL.

## Traceability

`aerotrace/trace.py` reads rule, requirement, component, test and anomaly from the passages, at each request. Nothing is stored except what people decide.

1. **Written links** come from plain rules ("Verifies SYS-BRK-002", "Component: BCU-20", "SRS 1-3 satisfies FR 1"). Each one can be shown at its page. A denial ("was not tested") makes no link, and a result that is not clear is never counted as a success.
2. **Suggested links** are for tests that name no requirement: the three closest requirements, by words and meaning. A person confirms or rejects. The name of that person stays with the link.

| Measured on public projects | Result |
| --- | --- |
| Links stated in three real PDF specifications (WARC Tools) | 144 of 144 found, 1 extra |
| Their requirements | 151 of 152 found |
| Suggestions: right requirement in the first 3, test cases of EBT | 92% [80, 100] |
| Suggestions: right requirement in first place, same set | 68% [48, 84] |

The reader was corrected on the WARC files, so the first two lines show that it can read them, not that it reads every format. The method of the suggestions was chosen on WARC and judged on EBT, which has only 25 test cases, hence the wide intervals. The model that reads question and passage together, the best for search, was slower and worse on WARC, so it is not used.

Run them again: `eval/run_trace.py` and `eval/run_links.py`.

**Limits.** Items need an identifier at the start (SYS-BRK-002, FR 12). Tables are read as plain text, so a link that exists only as a cell in a matrix is not found.

**Not yet:** the agent reads the regulations only. Scanned PDFs need text recognition first.

## Design

- **Six colours, one job each**, after the FAA table for flight deck displays: white for current data, cyan for what you can select, magenta for the active step, green for checked, amber for something missing, red for deleted or wrong. A word or a shape always says the same thing.
- **The aircraft** seen from above (`aircraft.tsx`) is a map of the rules: each of the 1,369 sections has a place that follows its subject (`craft.ts`). Search results, citations and deleted sentences are marked on it, and the Regulations page shows all the sections of one part of the aircraft. `scripts/build_map.py` rebuilds the data after an update of the rules.
- **The pictures** in `web/src/img` were generated with AI (Canva), and the home page says so. They show no real airline or aircraft type. `dawn` is behind the first screens, `plan` is the map.
- **The route** shows the work as waypoints: done, active, still ahead.
- **Saira**, a typeface with variable width, for headings and controls. **Atkinson Hyperlegible Next**, made for legibility, for reading.
- **Night is the default**, day and "same as the device" are in the menu.
- **The outcome map** has one stroke per question. Full height is good, so failures show as gaps, even in black and white.
- Outcomes use shape and colour, never colour alone.
