"""Evaluate link suggestion on two kinds of real ground truth.

A. Hidden links: cross-references written by the regulator. The citation text is masked, and
   the model must recover the linked sections.
B. Co-amendment: sections that were really changed by the same FAA amendment (2 to 25
   sections). Given one of them, find the others.

Compared: neighbours (closest section numbers), BM25, embeddings, BM25 with same part first
(the deployed rule), and a logistic regression over six features trained on hidden links.

Sections are split into train/test; test sections are never used as a query for training, and
pairs that contain a test section are removed from the training set.
"""

from collections import defaultdict

import numpy as np
from sklearn.linear_model import LogisticRegression

from aerotrace.config import Settings
from aerotrace.impact import LinkSuggester
from aerotrace.index import Encoder, cached_embeddings, tokenize
from aerotrace.parsing import load_corpus
from aerotrace.refs import ReferenceGraph
from common import bootstrap, save

K = (5, 10, 20)
FEATURES = ("bm25", "dense", "title", "same_subpart", "proximity", "same_part")


class LearnedLinks(LinkSuggester):
    """The comparison model: logistic regression over six simple features."""

    def __init__(self, sections, encoder, cache_dir):
        super().__init__(sections)
        self.vectors = cached_embeddings(encoder, self.masked, cache_dir)
        self.titles = [set(tokenize(sections[i].title)) for i in self.ids]
        self.subpart = np.array([f"{sections[i].part}|{sections[i].subpart}" for i in self.ids])
        self.rank = np.zeros(len(self.ids))
        for p in np.unique(self.part):
            idx = np.flatnonzero(self.part == p)
            self.rank[idx] = np.arange(len(idx))
        self.mean = self.scale = self.coef = None

    def features(self, section: str) -> np.ndarray:
        i = self.pos[section]
        t = self.titles[i]
        title = np.array([len(t & u) / max(len(t | u), 1) for u in self.titles])
        same_part = self.part == self.part[i]
        near = np.where(same_part, 1 / (1 + np.abs(self.rank - self.rank[i])), 0)
        return np.stack([self.similarity(section), self.vectors @ self.vectors[i], title,
                         self.subpart == self.subpart[i], near, same_part], axis=1).astype(float)  # fmt: skip

    def scores(self, section: str) -> np.ndarray:
        s = ((self.features(section) - self.mean) / self.scale) @ self.coef
        s[self.pos[section]] = -np.inf
        return s


def metrics(ranked: list[int], gold: set[int]) -> dict[str, float]:
    m = {f"recall@{k}": len(gold & set(ranked[:k])) / len(gold) for k in K}
    first = next((r for r, i in enumerate(ranked, 1) if i in gold), None)
    return m | {"mrr": 1 / first if first else 0.0}


def main() -> None:
    cfg = Settings()
    sections = load_corpus(cfg.corpus_dir)
    lm = LearnedLinks(sections, Encoder(cfg.model_dir / "minilm"), cfg.cache_dir)
    graph = ReferenceGraph(sections)
    linked = defaultdict(set)
    for e in graph.edges:
        linked[lm.pos[e.source]].add(lm.pos[e.target])
        linked[lm.pos[e.target]].add(lm.pos[e.source])

    rng = np.random.default_rng(0)
    nodes = np.array(sorted(linked))
    rng.shuffle(nodes)
    n_test = int(0.4 * len(nodes))
    test, train = set(nodes[:n_test].tolist()), nodes[n_test:].tolist()

    xs, ys = [], []
    n = len(lm.ids)
    for i in train:
        x = lm.features(lm.ids[i])
        pos = [j for j in linked[i] if j not in test]
        # Every other section is a negative. Sampling "hard" negatives by text similarity
        # would teach the model that similarity is bad.
        neg = set(range(n)) - linked[i] - test - {i}
        idx = pos + sorted(neg)
        xs.append(x[idx])
        ys += [1] * len(pos) + [0] * len(neg)
    x = np.concatenate(xs)
    mean, scale = x.mean(0), x.std(0)
    clf = LogisticRegression(C=1.0, max_iter=1000, class_weight="balanced")
    clf.fit((x - mean) / scale, ys)
    lm.mean, lm.scale, lm.coef = mean, scale, clf.coef_[0]
    print("weights", dict(zip(FEATURES, clf.coef_[0].round(2), strict=True)))

    def rankings(i: int, restrict=None) -> dict[str, list[int]]:
        f = lm.features(lm.ids[i])
        cols = {"neighbours": f[:, 4], "bm25": f[:, 0], "dense": f[:, 1],
                "bm25+same_part": f[:, 0] + f[:, 5], "learned": lm.scores(lm.ids[i])}  # fmt: skip
        # The deployed order: sections joined by an explicit citation first, then the model.
        if restrict is not None:
            explicit = np.isin(np.arange(n), list(linked[i]))
            cols["graph+bm25 (deployed)"] = f[:, 0] + 1e3 * explicit
            cols["graph+learned"] = cols["learned"] + 1e3 * explicit
        out = {}
        for name, s in cols.items():
            s = s.astype(float).copy()
            s[i] = -np.inf
            if restrict is not None:
                s[~restrict] = -np.inf
            out[name] = [int(j) for j in np.argsort(-s, kind="stable")[: max(K)]]
        return out

    def table(rows) -> dict:
        return {name: {k: bootstrap([r[name][k] for r in rows]) for k in rows[0][name]}
                for name in rows[0]}  # fmt: skip

    hidden = [{k: metrics(v, linked[i]) for k, v in rankings(i).items()} for i in sorted(test)]

    groups = defaultdict(set)
    for sid, s in sections.items():
        for number, _, date in s.amendments:
            groups[(number, date)].add(lm.pos[sid])
    groups = {k: v for k, v in groups.items() if 2 <= len(v) <= 25}
    co = []
    for (number, _), members in sorted(groups.items()):
        part = lm.part == int(number.split("-")[0].rstrip("A"))
        rows = [{k: metrics(v, members - {i}) for k, v in rankings(i, part).items()}
                for i in sorted(members)]  # fmt: skip
        # Average inside an amendment first, so large amendments do not dominate.
        co.append({name: {m: float(np.mean([r[name][m] for r in rows])) for m in rows[0][name]}
                   for name in rows[0]})  # fmt: skip

    # Paragraph-level versus section-level impact: how much review work is avoided?
    kept, total = 0, 0
    ratios = []
    for sid, incoming in graph.incoming.items():
        paths = {e.target_path[:1] for e in incoming if e.target_path}
        everything = {(e.source, e.source_path) for e in incoming}
        for p in {q.path[:1] for q in sections[sid].paragraphs if q.path}:
            hit = {(e.source, e.source_path) for e in graph.dependants(sid, p)}
            kept, total = kept + len(hit), total + len(everything)
            if paths:
                ratios.append(len(hit) / len(everything))

    result = {
        "graph": {"sections": n, "references": len(graph.edges),
                  "linked_pairs": len({frozenset((e.source, e.target)) for e in graph.edges})},
        "train_sections": len(train), "test_sections": len(test),
        "weights": dict(zip(FEATURES, clf.coef_[0].tolist(), strict=True)),
        "hidden_links": table(hidden),
        "co_amendment": {"amendments": len(co), "table": table(co)},
        "learned_minus_neighbours_recall@10": {
            "hidden_links": bootstrap([r["learned"]["recall@10"] - r["neighbours"]["recall@10"] for r in hidden]),
            "co_amendment": bootstrap([r["learned"]["recall@10"] - r["neighbours"]["recall@10"] for r in co]),
        },
        "learned_minus_bm25_same_part_recall@10": bootstrap(
            [r["learned"]["recall@10"] - r["bm25+same_part"]["recall@10"] for r in hidden]),
        "learned_minus_bm25_recall@10": {
            "hidden_links": bootstrap([r["learned"]["recall@10"] - r["bm25"]["recall@10"] for r in hidden]),
            "co_amendment": bootstrap([r["learned"]["recall@10"] - r["bm25"]["recall@10"] for r in co]),
        },
        "paragraph_level_review": {"items_section_level": total, "items_paragraph_level": kept,
                                   "reduction": 1 - kept / total},
    }  # fmt: skip
    save("impact.json", result)
    for name in ("hidden_links", "co_amendment"):
        t = result[name] if name == "hidden_links" else result[name]["table"]
        print("\n" + name)
        for sys_, m in t.items():
            print(
                f"  {sys_:11s}",
                "  ".join(f"{k}={v[0]:.3f} [{v[1]:.3f},{v[2]:.3f}]" for k, v in m.items()),
            )
    print({k: v for k, v in result.items() if k not in ("hidden_links", "co_amendment")}, len(co))


if __name__ == "__main__":
    main()
