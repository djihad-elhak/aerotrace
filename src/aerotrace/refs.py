"""Extract cross-references between sections and build the reference graph."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from .parsing import Section

PATH = r"(?:\((?:[a-z]{1,5}|[A-Z]|\d{1,2})\))"
REF_BLOCK = re.compile(
    rf"§§?\s*\d+\.\d+[a-z]?{PATH}*"
    rf"(?:\s*(?:,\s*and|,\s*or|,|and|or|through|to)\s*(?:§§?\s*)?(?:\d+\.\d+[a-z]?{PATH}*|{PATH}+))*"
)
ONE_REF = re.compile(rf"(\d+\.\d+[a-z]?)({PATH}*)|({PATH}+)")


@dataclass(frozen=True)
class Reference:
    source: str
    source_path: tuple[str, ...]
    target: str
    target_path: tuple[str, ...]


def _path(s: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\(([^)]+)\)", s))


def _key(section_id: str) -> tuple[int, int, str]:
    m = re.match(r"(\d+)\.(\d+)([a-z]?)", section_id)
    assert m
    return int(m[1]), int(m[2]), m[3]


def find_refs(text: str, known: set[str]) -> list[tuple[str, tuple[str, ...]]]:
    """All (section, paragraph path) pairs cited in `text`, limited to known sections."""
    out: list[tuple[str, tuple[str, ...]]] = []
    for block in REF_BLOCK.finditer(text):
        s, last, last_end = block[0], None, 0
        for m in ONE_REF.finditer(s):
            if m[1]:
                between = s[last_end : m.start()]
                if last and re.search(r"through|to", between):
                    lo, hi = _key(last), _key(m[1])
                    out += [(k, ()) for k in known if lo < _key(k) < hi]
                last = m[1]
                if last in known:
                    out.append((last, _path(m[2])))
            elif last in known:  # "§ 25.810(a)(1) and (d)": a further paragraph, same section
                out.append((last, _path(m[3])))
            last_end = m.end()
    return out


def mask_refs(text: str) -> str:
    return REF_BLOCK.sub("[REF]", text)


class ReferenceGraph:
    def __init__(self, sections: dict[str, Section]):
        known = set(sections)
        self.edges: set[Reference] = set()
        for s in sections.values():
            for p in s.paragraphs:
                for target, path in find_refs(p.text, known):
                    if target != s.id:
                        self.edges.add(Reference(s.id, p.path, target, path))
        self.incoming: dict[str, list[Reference]] = defaultdict(list)
        self.outgoing: dict[str, list[Reference]] = defaultdict(list)
        for e in sorted(self.edges, key=lambda e: (e.source, e.source_path, e.target)):
            self.incoming[e.target].append(e)
            self.outgoing[e.source].append(e)

    def dependants(self, section: str, path: tuple[str, ...] = ()) -> list[Reference]:
        """References that a change to `section``path` can affect.

        A citation matters if it points to the changed paragraph, to one of its children,
        or to a parent that contains it (including the whole section).
        """
        return [
            e
            for e in self.incoming.get(section, [])
            if e.target_path[: len(path)] == path or path[: len(e.target_path)] == e.target_path
        ]
