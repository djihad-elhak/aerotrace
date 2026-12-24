"""Read-only access to the regulation text and its reference graph. No language model involved."""

from __future__ import annotations

from functools import lru_cache

from aerotrace.config import PART_NAMES, Settings
from aerotrace.impact import ImpactAnalyzer, fmt
from aerotrace.index import BM25, contextual_text
from aerotrace.parsing import chunk_section, load_corpus
from aerotrace.refs import find_refs


class Regulations:
    def __init__(self) -> None:
        cfg = Settings()
        self.sections = load_corpus(cfg.corpus_dir)
        self.known = set(self.sections)
        self.impact = ImpactAnalyzer(self.sections)
        self.chunks = [
            c for s in self.sections.values() for c in chunk_section(s, cfg.max_chunk_words)
        ]
        self.bm25 = BM25([contextual_text(c) for c in self.chunks])

    def search(self, query: str, part: int | None, k: int = 20) -> list[dict]:
        scores = self.bm25.scores(query)
        out, seen = [], set()
        for i in scores.argsort()[::-1]:
            c = self.chunks[int(i)]
            if scores[i] <= 0 or len(out) >= k:
                break
            if (part and c.part != part) or c.section in seen:
                continue
            seen.add(c.section)
            out.append({"section": c.section, "citation": c.cite, "title": c.title, "part": c.part,
                        "excerpt": c.text[:320]})  # fmt: skip
        return out

    def section(self, section_id: str) -> dict:
        s = self.sections[section_id]
        return {
            "id": s.id, "title": s.title, "part": s.part, "part_name": PART_NAMES.get(s.part, ""),
            "subpart": s.subpart,
            "paragraphs": [{"path": list(p.path), "text": p.text} for p in s.paragraphs],
            "links": sorted({t for p in s.paragraphs for t, _ in find_refs(p.text, self.known)} - {s.id}),
            "cited_by": sorted({fmt(e.source, e.source_path) for e in self.impact.graph.incoming.get(s.id, [])}),
            "amendments": [{"number": n, "register": fr, "date": d} for n, fr, d in s.amendments],
        }  # fmt: skip

    def parts(self) -> list[dict]:
        count: dict[int, int] = {}
        for s in self.sections.values():
            count[s.part] = count.get(s.part, 0) + 1
        return [
            {"part": p, "name": PART_NAMES.get(p, ""), "sections": n}
            for p, n in sorted(count.items())
        ]


@lru_cache(maxsize=1)
def regulations() -> Regulations:
    return Regulations()
