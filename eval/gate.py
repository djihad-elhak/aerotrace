"""Quality gate on the search step, without a language model (about two minutes on a CPU).

Counts the questions of the first set whose right paragraph is among the 5 passages found. The
gate fails if more than `tolerance` questions are lost compared with gate.json.
The final test set (questions_v2.jsonl) is never used here: a set used for daily decisions stops
being a fair test.

Usage: python eval/gate.py [--corpus DIR] [--write]
"""

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from aerotrace.config import Settings
from aerotrace.parsing import load_corpus
from aerotrace.retrieve import Retriever
from common import HERE, covers, load


def measure(corpus: Path | None = None) -> dict:
    cfg = Settings()
    cfg = replace(cfg, corpus_dir=corpus) if corpus else cfg
    r = Retriever(load_corpus(cfg.corpus_dir), cfg)
    items = [i for split in ("dev", "test") for i in load(split)]
    found, refused, missed = 0, 0, []
    for i in items:
        hits = r.search(i["question"])
        if i["gold"]:
            ok = any(covers(h.chunk, i) for h in hits)
            found += ok
            missed += [] if ok else [i["id"]]
        else:
            refused += hits[0].score < cfg.min_score
    return {"found": found, "of": sum(bool(i["gold"]) for i in items), "refused": refused,
            "of_unanswerable": sum(not i["gold"] for i in items), "missed": missed}  # fmt: skip


def verdict(now: dict, base: dict) -> list[str]:
    problems = []
    if (now["of"], now["of_unanswerable"]) != (base["of"], base["of_unanswerable"]):
        return ["the questions changed: measure a new baseline with --write"]
    for key in ("found", "refused"):
        if now[key] < base[key] - base["tolerance"]:
            problems.append(f"{key}: {now[key]}, baseline {base[key]}")
    return problems


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--corpus", type=Path)
    p.add_argument("--write", action="store_true", help="store the result as the new baseline")
    a = p.parse_args()
    now, file = measure(a.corpus), HERE / "gate.json"
    print(json.dumps(now))
    if a.write:
        file.write_text(json.dumps(now | {"tolerance": 1}, indent=1), encoding="utf-8")
        return 0
    if problems := verdict(now, json.loads(file.read_text("utf-8"))):
        print("GATE FAILED:", "; ".join(problems), file=sys.stderr)
        return 1
    print("Gate passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
