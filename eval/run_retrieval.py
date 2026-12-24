"""Ablation of the retrieval stages. Usage: python eval/run_retrieval.py [dev|test]"""

import sys
import time

import numpy as np

from aerotrace.config import Settings
from aerotrace.parsing import load_corpus
from aerotrace.retrieve import MODES, Retriever
from common import bootstrap, covers, load, save


def main(split: str) -> None:
    cfg = Settings()
    r = Retriever(load_corpus(cfg.corpus_dir), cfg)
    items = [i for i in load(split) if i["gold"]]
    r.search("warm up")
    out = {"split": split, "n": len(items), "modes": {}, "per_question": {}}
    for mode in MODES:
        rows, latency = [], []
        for it in items:
            t = time.perf_counter()
            hits = r.search(it["question"], 10, mode)
            latency.append(time.perf_counter() - t)
            sec = next((n for n, h in enumerate(hits, 1) if h.chunk.section == it["section"]), None)
            par = next((n for n, h in enumerate(hits, 1) if covers(h.chunk, it)), None)
            rows.append({"id": it["id"], "section_rank": sec, "paragraph_rank": par})
        m = {}
        for level in ("section", "paragraph"):
            ranks = [x[f"{level}_rank"] or np.inf for x in rows]
            for k in (1, 5):
                m[f"{level}_hit@{k}"] = bootstrap([x <= k for x in ranks])
            m[f"{level}_mrr@10"] = bootstrap([1 / x for x in ranks])
        m["latency_p50_s"] = float(np.median(latency))
        out["modes"][mode], out["per_question"][mode] = m, rows
        print(f"{mode:14s}", "  ".join(
            f"{k}={v[0]:.3f} [{v[1]:.2f},{v[2]:.2f}]" if isinstance(v, tuple) else f"{k}={v:.2f}"
            for k, v in m.items()))  # fmt: skip
    a, b = (np.array([(x["paragraph_rank"] or 99) <= 5 for x in out["per_question"][m]], float)
            for m in ("full", "dense"))  # fmt: skip
    out["full_minus_dense_paragraph_hit@5"] = bootstrap(a - b)
    print("full - dense, paragraph hit@5:", out["full_minus_dense_paragraph_hit@5"])
    save(f"retrieval_{split}.json", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "test")
