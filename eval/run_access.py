"""Apply access rights before the search, or hide forbidden results after it?

Each of the 1,369 sections plays a private document. The reader may see the one that answers the
question and a random share of the others. Usage: python eval/run_access.py
"""

from dataclasses import fields

import numpy as np

from aerotrace.config import Settings
from aerotrace.library import PrivateChunk, PrivateIndex
from aerotrace.parsing import Chunk, load_corpus
from aerotrace.retrieve import Retriever
from common import bootstrap, covers, load, save

SHARES = (0.01, 0.05, 0.2, 0.5, 1.0)


def main() -> None:
    cfg = Settings()
    r = Retriever(load_corpus(cfg.corpus_dir), cfg)
    names = [f.name for f in fields(Chunk)]
    chunks = [
        PrivateChunk(**{n: getattr(c, n) for n in names}, document=c.section) for c in r.chunks
    ]
    owners = np.array([c.document for c in chunks])
    documents = np.unique(owners)
    everything = PrivateIndex(chunks, r.vectors)
    items = [i for split in ("dev", "test") for i in load(split) if i["gold"]]
    rng = np.random.default_rng(0)
    found = {way: {s: [] for s in SHARES} for way in ("before", "after")}
    shown = {s: [] for s in SHARES}
    for n, it in enumerate(items):
        open_search = [h for h, _ in everything.search(r, it["question"])[0]]
        for s in SHARES:
            allowed = set(documents[rng.random(len(documents)) < s]) | {it["section"]}
            keep = np.flatnonzero(np.isin(owners, list(allowed)))
            own = PrivateIndex([chunks[i] for i in keep], r.vectors[keep])
            before = sorted(own.search(r, it["question"])[0], key=lambda x: -x[0].score)
            after = [h for h in open_search if h.chunk.document in allowed]
            after.sort(key=lambda h: -h.score)
            found["before"][s].append(any(covers(h.chunk, it) for h, _ in before[: cfg.top_k]))
            found["after"][s].append(any(covers(h.chunk, it) for h in after[: cfg.top_k]))
            shown[s].append(min(len(after), cfg.top_k))
        print(f"\r{n + 1} of {len(items)}", end="", flush=True)
    out = {"n": len(items), "documents": len(documents), "top_k": cfg.top_k, "shares": {}}
    print()
    for s in SHARES:
        b, a = (np.array(found[way][s], float) for way in ("before", "after"))
        out["shares"][str(s)] = {
            "before": bootstrap(b), "after": bootstrap(a), "difference": bootstrap(b - a),
            "passages_left_after": float(np.mean(shown[s])),
        }  # fmt: skip
        print(f"may read {s:>4.0%}: before {b.mean():.0%}, after {a.mean():.0%}, "
              f"passages left after {np.mean(shown[s]):.1f} of {cfg.top_k}")  # fmt: skip
    save("access.json", out)


if __name__ == "__main__":
    main()
