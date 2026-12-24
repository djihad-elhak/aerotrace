"""Choose the refusal threshold on the dev split only."""

import numpy as np

from aerotrace.config import Settings
from aerotrace.parsing import load_corpus
from aerotrace.retrieve import Retriever
from common import load, save


def main() -> None:
    cfg = Settings()
    r = Retriever(load_corpus(cfg.corpus_dir), cfg)
    items = load("dev")
    scores = np.array([r.search(i["question"], 1)[0].score for i in items])
    pos = np.array([i["gold"] is not None for i in items])
    best = None
    for t in np.arange(-8, 6, 0.25):
        keep, refuse = (scores[pos] >= t).mean(), (scores[~pos] < t).mean()
        print(f"{t:6.2f}  answers kept {keep:.2f}  correct refusals {refuse:.2f}")
        j = keep + refuse
        if best is None or j > best[0] + 1e-9:
            best = (j, [t])
        elif abs(j - best[0]) < 1e-9:
            best[1].append(t)
    chosen = float(np.median(best[1]))
    print("chosen threshold (middle of the best range):", chosen, "range", best[1][0], best[1][-1])
    print("answerable, lowest:", np.sort(scores[pos])[:6].round(2))
    print("unanswerable, highest:", np.sort(scores[~pos])[::-1][:6].round(2))
    save("calibration_dev.json", {"threshold": chosen, "range": [float(best[1][0]), float(best[1][-1])],
         "answerable": scores[pos].round(3).tolist(), "unanswerable": scores[~pos].round(3).tolist()})  # fmt: skip


if __name__ == "__main__":
    main()
