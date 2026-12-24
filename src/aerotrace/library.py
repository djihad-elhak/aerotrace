"""Private documents next to the public regulations.

The rule of this module: it never filters. It receives only passages that the reader may see and
builds its index from them alone. So a forbidden passage cannot be ranked, cannot push a permitted
one out of the results, and cannot change the word statistics, which would reveal that it exists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from .index import BM25, contextual_text
from .parsing import Chunk
from .retrieve import Hit, Retriever

HEADING = re.compile(r"(?:\d+(?:\.\d+)*\.?|Appendix [A-Z]|Annex [A-Z])\s+[A-Z][^.;:]{2,80}")
# "SYS-BRK-002. The pressure shall...", "SRS 12 — The library shall...", "REQ-7 The system shall..."
# An item with an identifier is a passage of its own, so it can be cited and traced (trace.py)
_DASHED = r"[A-Z]{2,}[A-Z0-9]*(?:[-_][A-Z0-9]+)*[-_]\d+"
DEFINITION = re.compile(
    rf"(?:(?P<dashed>{_DASHED})\s*(?:[.:]|[–—]|\s-)\s+|(?P<spaced>[A-Z]{{2,6}} \d{{1,4}})\s*"
    rf"(?::|[–—]|\s-\s)\s*|(?P<bare>{_DASHED})\s+(?=[A-Z][a-z]))(?=\S)"
)
LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"})
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[])")


def sentences(text: str) -> list[str]:
    out: list[str] = []
    for s in SENTENCE.split(text):
        if out and re.fullmatch(_DASHED + r"[.:]", out[-1]):
            out[-1] += " " + s  # "SYS-BRK-002." is a name, not a sentence
        elif s:
            out.append(s)
    return out


@dataclass(frozen=True)
class PrivateChunk(Chunk):
    document: str = ""
    page: int = 0
    heading: str = ""


def _repeated(pages: list[str]) -> set[str]:
    """Headers and footers: the same first or last lines on most pages, whatever the page number."""
    seen: dict[str, int] = {}
    for p in pages:
        lines = [x.strip() for x in p.splitlines() if x.strip()]
        for x in {re.sub(r"\d+", "#", x) for x in lines[:3] + lines[-3:]}:
            seen[x] = seen.get(x, 0) + 1
    return {x for x, n in seen.items() if len(pages) >= 2 and n > 0.6 * len(pages)}


def split_pages(pages: list[str], max_words: int = 160) -> list[tuple[int, str, str]]:
    """(page, heading, text). A passage never crosses a page, so its page number is always exact."""
    noise, out = _repeated(pages), []
    at = {"page": 0, "heading": ""}
    words: list[str] = []  # the passage being filled
    lines: list[str] = []  # lines of the same paragraph, not yet cut into sentences

    def close_passage() -> None:
        if words:
            out.append((at["page"], at["heading"], " ".join(words)))
            words.clear()

    def close_paragraph() -> None:
        text = re.sub(r"(?<=[a-z])-\s(?=[a-z])", "", " ".join(lines))  # a word cut in two
        text = re.sub(r"(?<=[A-Z0-9])-\s(?=[A-Z0-9])", "-", text)  # an identifier cut in two
        lines.clear()
        for sentence in sentences(text):
            parts = sentence.split()
            if len(words) + len(parts) > max_words or DEFINITION.match(sentence):
                close_passage()
            while len(parts) > max_words:  # a table without punctuation
                words.extend(parts[:max_words])
                close_passage()
                parts = parts[max_words:]
            words.extend(parts)

    for at["page"], page in enumerate(pages, 1):
        for raw in page.translate(LIGATURES).splitlines():
            line = " ".join(raw.split())
            if not line or re.sub(r"\d+", "#", line) in noise:
                continue
            if HEADING.fullmatch(line):
                close_paragraph()
                close_passage()
                at["heading"] = line
            else:
                if DEFINITION.match(line):  # even when the line before has no final point
                    close_paragraph()
                lines.append(line)
        close_paragraph()
        close_passage()
    return out


def chunk(document: str, name: str, position: int, page: int, heading: str, text: str):
    return PrivateChunk(id=f"{document}#{position}", section="", part=0,
                        title=f"{name}. {heading}" if heading else name, cite=f"{name}, p. {page}",
                        paths=(), text=text, document=document, page=page, heading=heading)  # fmt: skip


class PrivateIndex:
    """Same method as the regulations: words + meaning, rank fusion, then careful reading."""

    def __init__(self, chunks: list[PrivateChunk], vectors: np.ndarray):
        self.chunks, self.vectors = chunks, vectors
        self.texts = [contextual_text(c) for c in chunks]
        self.bm25 = BM25(self.texts)

    def search(self, r: Retriever, query: str) -> tuple[list[tuple[Hit, dict]], dict]:
        cfg, query = r.settings, r.expand(query)
        order = lambda s: np.argsort(-s, kind="stable")[: cfg.n_candidates]  # noqa: E731
        rankings = [
            order(self.bm25.scores(query)),
            order(self.vectors @ r.encoder.encode([query])[0]),
        ]
        rankings.append(r._fuse(rankings))
        read = rankings[2][: cfg.n_rerank]
        scores = r.reranker.score(query, [self.texts[i] for i in read])
        place = [{int(i): n for n, i in enumerate(x, 1)} for x in rankings]
        found = [
            (Hit(self.chunks[i], float(s)),
             {"words": place[0].get(i), "meaning": place[1].get(i), "fused": place[2].get(i)})
            for i, s in zip(read, scores, strict=True)
        ]  # fmt: skip
        n = len(self.chunks)
        return found, {"parts": [], "searched": n, "of": n, "expanded": query, "read": len(read)}
