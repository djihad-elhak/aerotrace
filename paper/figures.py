"""Figures of the paper, drawn from the saved results only. Run: python paper/figures.py"""

import json
import math
import sys
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("pdf")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager

HERE = Path(__file__).parent
R = HERE.parent / "eval" / "results"
for f in Path("/usr/share/texmf/fonts/opentype/public/lm").glob("lmroman1*-*.otf"):
    font_manager.fontManager.addfont(f)
plt.rcParams.update({
    "font.family": "Latin Modern Roman", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6, "mathtext.fontset": "cm",
    "axes.titlesize": 8, "axes.labelsize": 8, "legend.fontsize": 7, "legend.frameon": False,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "pdf.fonttype": 3, "axes.unicode_minus": False,
})  # fmt: skip
INK, BLUE, RED, GREY, PALE = "#1c2733", "#2f6690", "#c8553d", "#8a949e", "#d5dce3"
TWO, ONE = 6.9, 3.32


def load(name):
    return json.loads((R / name).read_text("utf-8"))


def wilson(k, n, z=1.96):
    p, d = k / n, 1 + z * z / n
    c = (p + z * z / 2 / n) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n) / d
    return p, max(0, c - h), min(1, c + h)


def save(fig, name):
    fig.savefig(HERE / "figures" / f"{name}.pdf", bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def intervals(ax, y, k, n, color, **kw):
    p, lo, hi = wilson(k, n)
    ax.plot([100 * lo, 100 * hi], [y, y], color=color, lw=1.4, solid_capstyle="butt", zorder=2)
    ax.plot(100 * p, y, "o", ms=4.5, color=color, zorder=3, **kw)
    ax.annotate(
        f"{k}",
        (100 * p, y),
        xytext=(0, 4.5),
        textcoords="offset points",
        ha="center",
        fontsize=6.5,
        color=color,
    )


final = load("final_test_Qwen3-8B.json")
platform = {
    s["system"]: {i["question"]: i for i in s["items"]}
    for s in load("final_test_platform.json")["systems"]
}
kind = {
    q["id"]: q["kind"]
    for q in map(
        json.loads, (HERE.parent / "eval/questions_v2.jsonl").read_text("utf-8").splitlines()
    )
}
yes = [r for r in final["rows"] if r["gold"]]
no = [r for r in final["rows"] if not r["gold"]]


def counts(system):
    if system == "corrected":
        p = platform["aerotrace-v2"]
        return sum(p[r["id"]]["correct"] for r in yes), sum(p[r["id"]]["answered"] for r in no)
    return (
        sum(r["systems"][system]["correct"] for r in yes),
        sum(r["systems"][system]["answered"] for r in no),
    )


def main_result():
    names = [("extractive", "Best passage, no model"), ("rule_a", "AeroTrace, rule A"), ("rule_b", "AeroTrace, rule B"),
             ("rule_c", "AeroTrace, rule C"), ("plain_rag", "Plain RAG, may refuse"), ("corrected", "AeroTrace, corrected*")]  # fmt: skip
    fig, (a, b) = plt.subplots(1, 2, figsize=(TWO, 1.95), sharey=True, gridspec_kw={"wspace": 0.07})
    for y, (s, _) in enumerate(reversed(names)):
        c, f = counts(s)
        intervals(a, y, c, len(yes), BLUE, mfc="white" if s == "corrected" else BLUE)
        intervals(b, y, f, len(no), RED, mfc="white" if s == "corrected" else RED)
    a.set_yticks(range(len(names)), [n for _, n in reversed(names)])
    a.set_xlim(75, 100), b.set_xlim(0, 45), a.set_ylim(-0.5, 5.7)
    a.set_xlabel("Answerable questions answered correctly (%), $n=89$")
    b.set_xlabel("Unanswerable questions answered (%), $n=60$")
    for x in (a, b):
        (
            x.grid(axis="x", color=PALE, lw=0.5),
            x.tick_params(axis="y", length=0),
            x.set_axisbelow(True),
        )
    save(fig, "final")


def anatomy():
    short = {"The rules do not set this": "Not set by the rules", "In an appendix that our text does not include": "In a missing appendix",
             "Another US rule, not in our text": "Another US rule", "European rule, industry standard or guidance, not in our text": "European rule or guidance",
             "Specific product or company data": "Product or company data"}  # fmt: skip
    total = Counter(kind[r["id"]] for r in no)
    fig, (a, b) = plt.subplots(
        1, 2, figsize=(TWO, 1.75), gridspec_kw={"width_ratios": [1.12, 1], "wspace": 0.24}
    )
    order = ["The rules do not set this", "In an appendix that our text does not include", "Another US rule, not in our text",
             "European rule, industry standard or guidance, not in our text", "Specific product or company data"]  # fmt: skip
    rows = [
        ("rule_b", "AeroTrace, rule B", RED),
        ("plain_rag", "Plain RAG, may refuse", GREY),
        ("corrected", "AeroTrace, corrected*", BLUE),
    ]
    for j, (s, label, color) in enumerate(rows):
        wrong = Counter(
            kind[r["id"]]
            for r in no
            if (
                platform["aerotrace-v2"][r["id"]]["answered"]
                if s == "corrected"
                else r["systems"][s]["answered"]
            )
        )
        ys = [i * 1.0 + (j - 1) * 0.26 for i in range(5)]
        a.barh(ys, [wrong[k] for k in order], height=0.24, color=color, label=label)
        for y, k in zip(ys, order, strict=True):
            a.text(wrong[k] + 0.1, y, str(wrong[k]), va="center", fontsize=6, color=color)
    (
        a.set_yticks(range(5), [f"{short[k]} ({total[k]})" for k in order]),
        a.invert_yaxis(),
        a.set_xlim(0, 8),
    )
    a.set_xlabel("False answers"), a.legend(loc="lower right"), a.tick_params(axis="y", length=0)
    passage = sum(
        r["systems"]["rule_b"]["answered"] and not any(c["ok"] for c in r["claims"]) for r in no
    )
    claim = counts("rule_b")[1] - passage
    left = counts("corrected")[1]
    print(
        "rule B false answers: from the closest passage",
        passage,
        "from claims",
        claim,
        "left after correction",
        left,
    )
    wrote = sum(bool(platform["aerotrace-v2"][r["id"]]["claims"]) for r in no)
    (
        b.bar(0, passage, color=PALE, width=0.72),
        b.bar(0, claim, bottom=passage, color=RED, width=0.72),
    )
    (
        b.bar(1, claim, color=RED, width=0.72),
        b.bar(2, wrote, color=BLUE, width=0.72),
        b.bar(3, left, color=BLUE, width=0.72),
    )
    b.text(0, passage / 2, f"{passage}\nclosest\npassage", ha="center", va="center", fontsize=6)
    b.text(
        0,
        passage + claim / 2,
        f"{claim} claims",
        ha="center",
        va="center",
        fontsize=6,
        color="white",
    )
    for x, v in ((0, passage + claim), (1, claim), (2, wrote), (3, left)):
        b.text(x, v + 0.3, str(v), ha="center", fontsize=7)
    (
        b.set_xticks(
            range(4),
            ["Rule B", "Rule C:\nclaims only", "May refuse,\nno checks", "May refuse,\nchecks*"],
        ),
        b.set_ylabel("False answers of 60"),
    )
    b.set_ylim(0, 19.5), b.tick_params(axis="x", length=0)
    save(fig, "anatomy")


def threshold():
    s, t = np.array([r["score"] for r in yes]), np.array([r["score"] for r in no])
    auc = np.mean([(a > b) + 0.5 * (a == b) for a in s for b in t])
    fig, (a, b) = plt.subplots(1, 2, figsize=(ONE, 1.6), gridspec_kw={"wspace": 0.42})
    bins = np.arange(-12, 9.1, 1)
    (
        a.hist(t, bins, color=RED, alpha=0.75, label="no answer"),
        a.hist(s, bins, color=BLUE, alpha=0.75, label="answer"),
    )
    (
        a.axvline(0.25, color=INK, lw=0.8, ls="--"),
        a.set_xlabel("Score of best passage"),
        a.set_ylabel("Questions"),
        a.legend(
            loc="lower left",
            bbox_to_anchor=(-0.05, 1.0),
            ncols=2,
            handlelength=1,
            borderpad=0,
            columnspacing=1,
        ),
    )
    x = np.linspace(-12, 9, 400)
    (
        b.plot(x, [100 * np.mean(s >= v) for v in x], color=BLUE, lw=1.3),
        b.plot(x, [100 * np.mean(t >= v) for v in x], color=RED, lw=1.3),
    )
    (
        b.axvline(0.25, color=INK, lw=0.8, ls="--"),
        b.set_xlabel("Threshold"),
        b.set_ylabel("Passing (%)", labelpad=1),
        b.set_ylim(0, 103),
    )
    print(
        f"AUC {auc:.3f}; at 0.25: {np.sum(s >= 0.25)} of {len(s)}, {np.sum(t >= 0.25)} of {len(t)}; at 3: {np.sum(s >= 3)}, {np.sum(t >= 3)}"
    )
    save(fig, "threshold")


def retrieval():
    d = load("retrieval_test.json")["modes"]
    names = [
        ("bm25", "BM25"),
        ("dense", "Embeddings"),
        ("hybrid", "Fusion"),
        ("hybrid+rerank", "+ reranking"),
        ("full", "+ routing"),
    ]
    fig, ax = plt.subplots(figsize=(ONE, 1.6))
    for j, (m, label, color) in enumerate(
        (("paragraph_hit@1", "first", BLUE), ("paragraph_hit@5", "first five", GREY))
    ):
        v = np.array([d[n][m] for n, _ in names]) * 100
        x = np.arange(5) + (j - 0.5) * 0.36
        ax.bar(x, v[:, 0], 0.34, color=color, label=label)
        ax.errorbar(
            x,
            v[:, 0],
            yerr=[v[:, 0] - v[:, 1], v[:, 2] - v[:, 0]],
            fmt="none",
            ecolor=INK,
            elinewidth=0.6,
            capsize=1.5,
        )
        for a, b in zip(x, v[:, 0], strict=True):
            ax.text(a, 3, f"{b:.0f}", ha="center", fontsize=6.5, color="white")
    (
        ax.set_xticks(range(5), [n for _, n in names]),
        ax.set_ylim(0, 118),
        ax.set_yticks([0, 50, 100]),
        ax.set_ylabel("Right paragraph (%)"),
    )
    (
        ax.legend(ncols=2, loc="upper left", title=None, handlelength=1),
        ax.tick_params(axis="x", length=0),
    )
    save(fig, "retrieval")


def impact():
    d = load("impact.json")
    names = [("neighbours", "Neighbours", GREY, ":"), ("dense", "Embeddings", GREY, "--"), ("bm25", "BM25", GREY, "-"),
             ("learned", "Learned model", RED, "-"), ("bm25+same_part", "BM25, same part first", BLUE, "-")]  # fmt: skip
    fig, axes = plt.subplots(1, 2, figsize=(TWO, 1.75), sharey=True, gridspec_kw={"wspace": 0.08})
    for ax, table, title in ((axes[0], d["hidden_links"], f"A. Hidden cross-references ({d['test_sections']} sections)"),
                             (axes[1], d["co_amendment"]["table"], f"B. Sections amended together ({d['co_amendment']['amendments']} amendments)")):  # fmt: skip
        for i, (m, label, color, ls) in enumerate(names):
            v = np.array([table[m][f"recall@{k}"] for k in (5, 10, 20)]) * 100
            x = np.arange(3) + (i - 2) * 0.05
            ax.errorbar(
                x,
                v[:, 0],
                yerr=[v[:, 0] - v[:, 1], v[:, 2] - v[:, 0]],
                color=color,
                ls=ls,
                marker="o",
                ms=3,
                lw=1.2,
                elinewidth=0.6,
                label=label,
            )
        if "graph+bm25 (deployed)" in table:
            v = np.array([table["graph+bm25 (deployed)"][f"recall@{k}"] for k in (5, 10, 20)]) * 100
            ax.errorbar(
                np.arange(3) + 0.15,
                v[:, 0],
                yerr=[v[:, 0] - v[:, 1], v[:, 2] - v[:, 0]],
                color=INK,
                marker="s",
                ms=3,
                lw=1.2,
                elinewidth=0.6,
                label="Citations, then BM25",
            )
        (
            ax.set_xticks(range(3), ["top 5", "top 10", "top 20"]),
            ax.set_title(title, loc="left"),
            ax.grid(axis="y", color=PALE, lw=0.5),
        )
    axes[0].set_ylabel("Linked sections found (%)"), axes[0].set_ylim(0, 85)
    axes[1].legend(
        ncols=6,
        loc="upper center",
        bbox_to_anchor=(-0.04, -0.17),
        columnspacing=1.2,
        handlelength=2,
    )
    save(fig, "impact")


if __name__ == "__main__":
    (HERE / "figures").mkdir(exist_ok=True)
    for f in (main_result, anatomy, threshold, retrieval, impact):
        f()
    sys.exit(0)
