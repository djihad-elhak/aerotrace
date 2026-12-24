"""Can a missing trace link be suggested? Measured on two published projects with known links.

EBT: 41 requirements and 25 test cases of a university project. WARC: requirements of a web archive
tool at two levels. The files have no licence, so they are not copied here:

    git clone https://github.com/thearod5/tracer ../tracer
    python eval/run_links.py ../tracer

The setting is chosen on WARC and judged on EBT, the set with real test cases.
"""

import csv
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

from aerotrace.config import Settings
from aerotrace.index import CrossEncoder, Encoder
from aerotrace.trace import METHODS, similarity
from common import bootstrap, save

COMMIT = "67ee3d7296fb4c788c111387b335ab9804815655"


def ebt(root: Path):
    root /= "SAMPLE_EBT/Originals"

    def table(file):
        with (root / file).open(encoding="utf-8-sig", errors="replace", newline="") as f:
            return {r["id"].strip(): " ".join(r["text"].split()) for r in csv.DictReader(f)}

    high, low = table("requirements/Requirements.csv"), table("testcases/TestCases.csv")
    # The tests end with old section numbers, a hint that new documents would not have
    low = {k: re.sub(r"\([\d.?,\s]+\)", "", t).removeprefix("Test case: ") for k, t in low.items()}
    links = set()
    for line in (root / "AnswersRequirements2Testcases.txt").read_text("utf-8").splitlines():
        a, *rest = line.split()
        links |= {(a, b) for b in rest}
    return high, low, links


def warc(root: Path):
    root /= "SAMPLE_WARC/Originals"

    def folder(*names):
        out = {}
        for n in names:
            for f in sorted((root / n).glob("*.txt")):
                text = " ".join(f.read_text("utf-8", errors="replace").split())
                out[f.stem] = re.sub(r"^\w+ ?\d+ - ", "", text)
        return out

    links = set()
    for n in ("FRStoSRS.txt", "NFRtoSRS.txt"):
        for line in (root / n).read_text("utf-8").splitlines():
            a, *rest = line.split() or ["%"]
            links |= {(Path(a).stem, Path(b).stem) for b in rest}
    return folder("FRS", "NFR"), folder("SRS"), links


def average_precision(scores: np.ndarray, right: np.ndarray) -> float:
    hits = right[np.argsort(-scores, kind="stable")]
    return float((np.cumsum(hits) / np.arange(1, len(hits) + 1))[hits].mean())


def judge(scores: np.ndarray, truth: np.ndarray) -> dict:
    """For each lower item with a known parent: is the parent near the top of the suggestions?"""
    rows = [i for i in range(len(truth)) if truth[i].any()]
    ap = [average_precision(scores[i], truth[i]) for i in rows]
    top = {
        k: [bool(truth[i][np.argsort(-scores[i], kind="stable")[:k]].any()) for i in rows]
        for k in (1, 3)
    }
    return {"n": len(rows), "map": bootstrap(ap), "top1": bootstrap(top[1]),
            "top3": bootstrap(top[3])}  # fmt: skip


def main() -> None:
    repo = Path(sys.argv[1])
    at = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,  # noqa: S603, S607
                        text=True).stdout.strip()  # fmt: skip
    if at != COMMIT:
        print(f"Warning: the published numbers used commit {COMMIT[:10]}, this is {at[:10]}")
    cfg = Settings()
    models = Encoder(cfg.model_dir / "minilm"), CrossEncoder(cfg.model_dir / "reranker")
    out = {"commit": COMMIT, "sets": {}}
    for name, load in (("WARC", warc), ("EBT", ebt)):
        high, low, links = load(repo / "res" / "datasets")
        links = {(a, b) for a, b in links if a in high and b in low}
        truth = np.array([[(h, x) in links for h in high] for x in low])
        d = out["sets"][name] = {"high": len(high), "low": len(low), "links": len(links),
                                 "chance_top1": float(truth[truth.any(1)].mean()), "methods": {}}  # fmt: skip
        print(f"\n{name}: {len(high)} x {len(low)}, {len(links)} links")
        for m in METHODS:
            s = similarity(list(low.values()), list(high.values()), m, *models)
            d["methods"][m] = r = judge(s, truth)
            print(f"  {m:8s}", "  ".join(f"{k} {r[k][0]:.2f} [{r[k][1]:.2f}, {r[k][2]:.2f}]"
                                         for k in ("map", "top1", "top3")))  # fmt: skip
    out["chosen_on_warc"] = max(METHODS, key=lambda m: out["sets"]["WARC"]["methods"][m]["map"][0])
    print("\nChosen on WARC:", out["chosen_on_warc"])
    save("links.json", out)


if __name__ == "__main__":
    main()
