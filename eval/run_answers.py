"""Compare systems on the same questions and the same language model.

closed_book  the LLM alone
naive_rag    the LLM with the top passages, no refusal, no verification
aerotrace    refusal threshold + verified claims; verbatim extract if no claim survives
             (+source: with the verbatim cited passages that the interface always shows below)
extractive   no LLM: best passage shown verbatim, with the refusal threshold

Usage: python eval/run_answers.py [dev|test] [--replay FILE]
--replay rescores the saved model outputs of an earlier run without calling a model.
--outputs FILE keeps every raw model output (JSON lines). A run that stops can be resumed, and
          several files, one per machine, can be joined with cat before scoring.
--shard I/N   only generate the outputs of every Nth question, then stop (needs --outputs).
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

from aerotrace.llm import from_env
from aerotrace.pipeline import Pipeline, build_messages, judge, parse_claims, schema_for
from aerotrace.verify import normalize, numbers
from common import bootstrap, load, save

CLOSED = ("You answer questions about US airworthiness regulations (14 CFR) for engineers in one "
          "or two short sentences. If you do not know, reply exactly: I don't know.")  # fmt: skip


def strip_think(s: str) -> str:
    return re.sub(r"<think>.*?</think>", "", s, flags=re.S).strip()


def has_facts(text: str, item: dict) -> bool:
    t = normalize(text)
    return all(re.search(f, t) for f in item["facts"])


class Replay:
    def __init__(self, path: str):
        saved = json.loads(Path(path).read_text("utf-8"))
        self.name = saved["model"]
        self.timing = {r["id"]: r["generation_s"] for r in saved["rows"]}
        self.rows = {r["question"]: r for r in saved["rows"]}


class Recorder:
    """Raw outputs by question. Written after each answer, so nothing is lost if a run stops."""

    def __init__(self, path: str | None):
        self.path = Path(path) if path else None
        self.rows = {}
        if self.path and self.path.exists():
            for line in self.path.read_text("utf-8").splitlines():
                row = json.loads(line)
                self.rows[row["id"]] = row

    @property
    def model(self) -> str | None:
        names = {r["model"] for r in self.rows.values()}
        if len(names) > 1:
            sys.exit(f"The outputs come from different models: {sorted(names)}")
        return names.pop() if names else None

    def get(self, item: dict, llm, messages: list[dict], schema: dict) -> dict:
        if row := self.rows.get(item["id"]):
            return row
        if llm is None:
            sys.exit(f"No saved output for {item['id']} and no model to produce it")
        t = time.perf_counter()
        rag = llm.complete(messages, schema)
        seconds = time.perf_counter() - t
        closed = strip_think(llm.complete(
            [{"role": "system", "content": CLOSED},
             {"role": "user", "content": item["question"] + " /no_think"}], max_tokens=120))  # fmt: skip
        row = {"id": item["id"], "model": llm.name, "rag": rag, "closed_book": closed,
               "generation_s": seconds}  # fmt: skip
        self.rows[item["id"]] = row
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row


def generate(split: str, outputs: str, shard: str) -> None:
    pipe, rec = Pipeline(), Recorder(outputs)
    llm = from_env(pipe.settings.model_dir)
    i, n = map(int, shard.split("/"))
    for it in load(split)[i::n]:
        hits = pipe.retriever.search(it["question"], pipe.settings.top_k)
        rec.get(it, llm, build_messages(it["question"], hits), schema_for(len(hits)))
        print(it["id"], f"{rec.rows[it['id']]['generation_s']:.0f}s", flush=True)


def main(split: str, replay: str | None = None, outputs: str | None = None) -> None:
    pipe = Pipeline()
    rec = Recorder(outputs)
    complete = bool(rec.rows) and all(i["id"] in rec.rows for i in load(split))
    llm = Replay(replay) if replay else None if complete else from_env(pipe.settings.model_dir)
    model = rec.model or (llm.name if llm else None)
    if model is None:
        sys.exit("This evaluation needs a language model (see README)")
    cfg, items, rows = pipe.settings, load(split), []
    for n, it in enumerate(items, 1):
        q, row = it["question"], {"id": it["id"], "question": it["question"], "gold": it["gold"]}
        t = time.perf_counter()
        hits = pipe.retriever.search(q, cfg.top_k)
        row["retrieval_s"] = time.perf_counter() - t
        old = llm.rows[q] if replay else None
        if old:
            cites = [h.chunk.cite for h in hits]
            proposed = [(f"S{cites.index(c['cite']) + 1}", c["text"]) for c in old["claims"]]
            made = old
        else:
            made = rec.get(it, llm, build_messages(q, hits), schema_for(len(hits)))
            proposed = [x for x in parse_claims(made["rag"]) if re.fullmatch(r"S\d+", x[0])]
            proposed = [x for x in proposed if 1 <= int(x[0][1:]) <= len(hits)]
        row["generation_s"], closed = made["generation_s"], made["closed_book"]
        claims = []
        for source, text in proposed:
            hit = hits[int(source[1:]) - 1]
            c = judge(pipe.retriever, q, text, hit, cfg)
            claims.append({"text": text, "cite": c.citation, "section": hit.chunk.section,
                           "ok": c.supported, "reason": c.reason, "source_text": hit.chunk.text})  # fmt: skip
        row["claims"], row["score"] = claims, round(hits[0].score, 2)
        in_scope = hits[0].score >= cfg.min_score
        kept = [c for c in claims if c["ok"]]
        row["closed_book"] = closed
        context = " ".join(h.chunk.text for h in hits)
        extract = hits[0].chunk.text
        answers = {
            "closed_book": None if re.search(r"i don.t know", closed, re.I) else closed,
            "naive_rag": " ".join(c["text"] for c in claims) or None,
            "aerotrace": None if not in_scope else " ".join(c["text"] for c in kept) or extract,
            "aerotrace+source": None
            if not in_scope
            else " ".join([c["text"] + " " + c["source_text"] for c in kept] or [extract]),
            "extractive": extract if in_scope else None,
        }
        row["mode"] = "refused" if not in_scope else ("answered" if kept else "extract")
        row["systems"] = {
            k: {"answered": a is not None,
                "correct": bool(a and it["gold"] and has_facts(a, it)),
                "ungrounded_number": bool(a and numbers(a) - numbers(context) - {"1"})}
            for k, a in answers.items()
        }  # fmt: skip
        row["cites_gold"] = any(c["section"] == it["section"] for c in kept)
        row["stray_claims"] = sum(c["section"] != it["section"] for c in kept) if it["gold"] else 0
        for c in claims:
            del c["source_text"]
        rows.append(row)
        print(f"{n}/{len(items)} {it['id']} {row['mode']}", flush=True)

    pos, neg = [r for r in rows if r["gold"]], [r for r in rows if not r["gold"]]
    summary = {}
    for k in ("closed_book", "naive_rag", "aerotrace", "aerotrace+source", "extractive"):

        def rate(rs, f, k=k):
            return bootstrap([f(r["systems"][k]) for r in rs])

        summary[k] = {
            "correct": rate(pos, lambda s: s["correct"]),
            "wrong_or_incomplete": rate(pos, lambda s: s["answered"] and not s["correct"]),
            "no_answer": rate(pos, lambda s: not s["answered"]),
            "answers_unanswerable": rate(neg, lambda s: s["answered"]),
            "ungrounded_number": rate(rows, lambda s: s["ungrounded_number"]),
        }
    shown = [r for r in pos if r["mode"] == "answered"]
    out = {
        "split": split, "model": model, "n_answerable": len(pos), "n_unanswerable": len(neg),
        "systems": summary,
        "aerotrace_detail": {
            "generated_answer_share": len(shown) / len(pos),
            "generated_and_correct": sum(r["systems"]["aerotrace"]["correct"] for r in shown),
            "generated": len(shown),
            "answers_with_claim_from_another_section": sum(r["stray_claims"] > 0 for r in shown),
            "cites_gold_section": sum(r["cites_gold"] for r in shown),
            "claims_total": sum(len(r["claims"]) for r in rows),
            "claims_rejected": sum(not c["ok"] for r in rows for c in r["claims"]),
        },
        "latency_p50_s": {k: float(np.median([r[k] for r in rows]))
                          for k in ("retrieval_s", "generation_s")},
        "rows": rows,
    }  # fmt: skip
    save(f"answers_{split}_{re.sub(r'[^A-Za-z0-9.]+', '-', model)}.json", out)
    for k, m in summary.items():
        print(
            f"{k:17s}", "  ".join(f"{a}={v[0]:.2f} [{v[1]:.2f},{v[2]:.2f}]" for a, v in m.items())
        )
    print(out["aerotrace_detail"], out["latency_p50_s"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("split", nargs="?", default="test", choices=["dev", "test"])
    p.add_argument("--replay")
    p.add_argument("--outputs")
    p.add_argument("--shard")
    a = p.parse_args()
    if a.shard:
        generate(a.split, a.outputs or p.error("--shard needs --outputs"), a.shard)
    else:
        main(a.split, a.replay, a.outputs)
