"""Change-impact analysis: which requirements and test sheets does a modification touch?

Three layers, from certain to suggested:
  1. direct      paragraphs that cite the changed paragraph (from the reference graph)
  2. transitive  paragraphs that cite those paragraphs
  3. suggested   sections with no explicit link, ranked by text similarity for human review
"""

from __future__ import annotations

import csv
import difflib
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .index import BM25
from .parsing import Section
from .refs import ReferenceGraph, _key, _path, mask_refs
from .verify import numbers

CITE = re.compile(r"^\s*§?\s*(\d+\.\d+[a-z]?)((?:\([^)]+\))*)\s*$")


def parse_citation(cite: str) -> tuple[str, tuple[str, ...]]:
    m = CITE.match(cite)
    if not m:
        raise ValueError(f"Not a citation: {cite!r}. Expected something like 25.1309(b)(1)")
    return m[1], _path(m[2])


def fmt(section: str, path: tuple[str, ...]) -> str:
    return f"§ {section}" + "".join(f"({p})" for p in path)


@dataclass(frozen=True)
class Change:
    citation: str
    kind: str  # "added" | "removed" | "modified"
    before: str
    after: str
    numbers_changed: bool


def diff_sections(old: Section, new: Section) -> list[Change]:
    """Paragraph-level comparison of two versions of one section."""

    def by_path(s: Section) -> dict[tuple[str, ...], str]:
        out: dict[tuple[str, ...], str] = {}
        for p in s.paragraphs:
            out[p.path] = f"{out[p.path]} {p.text}" if p.path in out else p.text
        return out

    a, b = by_path(old), by_path(new)
    changes = []
    for path in sorted(a.keys() | b.keys()):
        x, y = a.get(path, ""), b.get(path, "")
        if x != y:
            kind = "added" if not x else "removed" if not y else "modified"
            changes.append(Change(fmt(new.id, path), kind, x, y, numbers(x) != numbers(y)))
    return changes


def word_diff(before: str, after: str) -> str:
    """Readable inline difference: [-removed-] {+added+}."""
    a, b = before.split(), after.split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(" ".join(a[i1:i2]))
        else:
            if i2 > i1:
                out.append("[-" + " ".join(a[i1:i2]) + "-]")
            if j2 > j1:
                out.append("{+" + " ".join(b[j1:j2]) + "+}")
    return " ".join(out)


class LinkSuggester:
    """Ranks sections that may be affected although no explicit citation exists.

    Rule: BM25 similarity of the texts, same part first. Citations are masked before
    indexing, so the score never relies on a reference the graph already knows. A learned
    model over six features was compared and did worse (eval/run_impact.py), so the simple
    rule is used.
    """

    def __init__(self, sections: dict[str, Section]):
        self.ids = sorted(sections, key=_key)
        self.pos = {s: i for i, s in enumerate(self.ids)}
        self.masked = [f"{sections[i].title}. {mask_refs(sections[i].text)}" for i in self.ids]
        self.bm25 = BM25(self.masked)
        self.part = np.array([sections[i].part for i in self.ids])

    def similarity(self, section: str) -> np.ndarray:
        i = self.pos[section]
        s = self.bm25.scores(self.masked[i])
        return s / max(s[i], 1e-9)

    def suggest(self, section: str, exclude: set[str], k: int = 10) -> list[tuple[str, float]]:
        i = self.pos[section]
        sim = self.similarity(section)
        order = np.argsort(-(sim + (self.part == self.part[i])), kind="stable")
        ranked = [j for j in order if j != i and self.ids[j] not in exclude and sim[j] > 0]
        return [(self.ids[j], float(sim[j])) for j in ranked[:k]]


@dataclass(frozen=True)
class Sheet:
    id: str
    title: str
    covers: tuple[str, ...]


def load_test_sheets(path: Path) -> list[Sheet]:
    """CSV with columns id,title,covers. `covers` holds citations separated by ';'."""
    with path.open(encoding="utf-8", newline="") as f:
        return [
            Sheet(r["id"], r["title"], tuple(c.strip() for c in r["covers"].split(";")))
            for r in csv.DictReader(f)
        ]


class ImpactAnalyzer:
    def __init__(self, sections: dict[str, Section]):
        self.sections = sections
        self.graph = ReferenceGraph(sections)
        self.suggester = LinkSuggester(sections)

    def analyze(self, citation: str, sheets: list[Sheet] | None = None, k: int = 10) -> dict:
        section, path = parse_citation(citation)
        if section not in self.sections:
            raise KeyError(f"§ {section} is not in the indexed corpus")
        known_paths = {p.path[: len(path)] for p in self.sections[section].paragraphs}
        if path and path not in known_paths:
            raise KeyError(f"{fmt(section, path)} does not exist in § {section}")
        direct = self.graph.dependants(section, path)
        direct_ids = {(e.source, e.source_path) for e in direct}
        transitive = {}
        for e in direct:
            for f in self.graph.dependants(e.source, e.source_path):
                key = (f.source, f.source_path)
                if f.source != section and key not in direct_ids:
                    transitive.setdefault(key, fmt(e.source, e.source_path))
        linked = {section} | {e.source for e in direct} | {s for s, _ in transitive}
        out = {
            "changed": fmt(section, path),
            "title": self.sections[section].title,
            "direct": [
                {"citation": fmt(s, p), "title": self.sections[s].title}
                for s, p in sorted(direct_ids, key=lambda x: (_key(x[0]), x[1]))
            ],
            "transitive": [
                {"citation": fmt(s, p), "title": self.sections[s].title, "via": via}
                for (s, p), via in sorted(
                    transitive.items(), key=lambda x: (_key(x[0][0]), x[0][1])
                )
            ],
            "suggested": [
                {"citation": fmt(s, ()), "title": self.sections[s].title, "similarity": round(v, 2)}
                for s, v in self.suggester.suggest(section, linked, k)
            ],
        }
        if sheets is not None:
            out["test_sheets"] = self._sheets(section, path, direct_ids, sheets)
        return out

    @staticmethod
    def _sheets(section, path, direct_ids, sheets) -> list[dict]:
        def overlap(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
            return a[: len(b)] == b or b[: len(a)] == a

        hits = []
        for t in sheets:
            level = None
            for cite in t.covers:
                s, p = parse_citation(cite)
                if s == section and overlap(p, path):
                    level = "rerun: covers the changed paragraph"
                    break
                if any(s == ds and overlap(p, dp) for ds, dp in direct_ids):
                    level = "review: covers a requirement that cites the change"
            if level:
                hits.append(asdict(t) | {"impact": level})
        return sorted(hits, key=lambda h: (not h["impact"].startswith("rerun"), h["id"]))
