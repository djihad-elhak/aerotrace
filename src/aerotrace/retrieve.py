"""Hybrid retrieval: product routing -> BM25 + dense -> rank fusion -> cross-encoder."""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from .config import PART_NAMES, Settings
from .index import BM25, CrossEncoder, Encoder, cached_embeddings, contextual_text
from .parsing import Chunk, Section, chunk_section

MODES = ("bm25", "dense", "hybrid", "hybrid+rerank", "full")

# The same subject is regulated separately for each product type (25.1309, 27.1309, 29.1309...).
# When the question names the product, passages for other products are wrong answers.
ROUTES: list[tuple[str, set[int]]] = [
    (r"transport[- ]category (?:rotorcraft|helicopter)|large (?:rotorcraft|helicopter)", {29}),
    (r"normal[- ]category (?:rotorcraft|helicopter)|(?:small|light) (?:rotorcraft|helicopter)",
     {27}),
    (r"rotorcraft|helicopter", {27, 29}),
    (r"transport[- ]category|airliner|large (?:aeroplane|airplane)|transport (?:aeroplane|airplane)"
     r"|transport aircraft", {25, 26}),
    (r"normal[- ]category (?:aeroplane|airplane)|(?:small|light) (?:aeroplane|airplane)", {23}),
    (r"aircraft engines?\b|engine (?:type )?certification|engine manufacturer|turbine engine must"
     r"|engine model", {33}),
    (r"propeller (?:type )?certification|propeller manufacturer|certif\w+ (?:a|the) propeller",
     {35}),
]  # fmt: skip
EXPLICIT_PART = re.compile(r"\b(?:part|far|cs|14 cfr)[- ]?(\d{1,2})\b(?!\.)", re.I)
EXPLICIT_SECTION = re.compile(r"\b(\d{1,2}\.\d{1,4}[a-z]?)\b")


# Abbreviations used by engineers but missing from the official list in § 1.2.
EXTRA_ABBREVIATIONS = {
    "STC": "supplemental type certificate",
    "TC": "type certificate",
    "PC": "production certificate",
    "AD": "airworthiness directive",
    "CVR": "cockpit voice recorder",
    "FDR": "flight data recorder",
    "ELT": "emergency locator transmitter",
    "MTOW": "maximum takeoff weight",
    "ICA": "instructions for continued airworthiness",
    "LOV": "limit of validity",
    "WFD": "widespread fatigue damage",
}


def abbreviations(sections: dict[str, Section]) -> dict[str, str]:
    """Read "OEI means one engine inoperative." style entries from the corpus itself."""
    found = dict(EXTRA_ABBREVIATIONS)
    if "1.2" in sections:
        for p in sections["1.2"].paragraphs:
            if m := re.match(r"([A-Z][A-Z]{2,7}) means (?:an? )?([^.]+)\.", p.text):
                found.setdefault(m[1], m[2])
    return found


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float


def route(query: str, parts: set[int]) -> set[int] | None:
    named = {int(p) for p in EXPLICIT_PART.findall(query)} & parts
    if named:
        return named
    for pattern, target in ROUTES:
        if re.search(pattern, query, re.I):
            return target
    return None


class Retriever:
    def __init__(self, sections: dict[str, Section], settings: Settings):
        self.settings = settings
        self.sections = sections
        self.chunks: list[Chunk] = [
            c for s in sections.values() for c in chunk_section(s, settings.max_chunk_words)
        ]
        self.texts = [contextual_text(c) for c in self.chunks]
        self.parts = np.array([c.part for c in self.chunks])
        self.section_ids = np.array([c.section for c in self.chunks])
        self.abbreviations = abbreviations(sections)
        self.bm25 = BM25(self.texts)
        self.encoder = Encoder(settings.model_dir / "minilm")
        self.reranker = CrossEncoder(settings.model_dir / "reranker")
        self.vectors = cached_embeddings(self.encoder, self.texts, settings.cache_dir)

    def _fuse(self, rankings: list[np.ndarray]) -> list[int]:
        fused: dict[int, float] = {}
        for r in rankings:
            for rank, i in enumerate(r):
                fused[int(i)] = fused.get(int(i), 0.0) + 1 / (self.settings.rrf_k + rank + 1)
        return sorted(fused, key=lambda i: -fused[i])

    def expand(self, query: str) -> str:
        """Spell out known abbreviations: "an STC" -> "an STC (supplemental type certificate)"."""

        def full(m: re.Match) -> str:
            meaning = self.abbreviations.get(m[1])
            return f"{m[0]} ({meaning})" if meaning else m[0]

        return re.sub(r"\b([A-Z]{2,8})s?\b", full, query)

    def relevance(self, query: str, claim: str, source: Chunk) -> float:
        """Does this claim answer the question? Same scale as passage scores.

        The claim is scored with its section title and product type: "8 pounds" alone means
        nothing, "Bird strike damage. Transport category airplanes. 8 pounds" does.
        """
        text = f"{source.title}. {PART_NAMES.get(source.part, '')}. {claim}"
        return float(self.reranker.score(self.expand(query), [text])[0])

    def search(self, query: str, k: int | None = None, mode: str = "full",
               trace: dict | None = None) -> list[Hit]:  # fmt: skip
        """The k best passages. `trace` is filled with what each stage did, for the interface."""
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        cfg = self.settings
        k = k or cfg.top_k
        allowed = np.ones(len(self.chunks), dtype=bool)
        if mode == "full" and (target := route(query, set(self.parts.tolist()))):
            allowed = np.isin(self.parts, list(target))
        if mode == "full":
            query = self.expand(query)

        def top(scores: np.ndarray) -> np.ndarray:
            s = np.where(allowed, scores, -np.inf)
            order = np.argsort(-s, kind="stable")[: max(cfg.n_candidates, k)]
            return order[np.isfinite(s[order])]

        lexical = self.bm25.scores(query)
        if mode == "bm25":
            return [Hit(self.chunks[i], float(lexical[i])) for i in top(lexical)[:k]]
        dense = self.vectors @ self.encoder.encode([query])[0]
        if mode == "dense":
            return [Hit(self.chunks[i], float(dense[i])) for i in top(dense)[:k]]
        by_words, by_meaning = top(lexical), top(dense)
        fused = self._fuse([by_words, by_meaning])
        if mode == "hybrid":
            return [Hit(self.chunks[i], 1.0 / (r + 1)) for r, i in enumerate(fused[:k])]

        candidates = fused[: max(cfg.n_rerank, k)]
        if mode == "full":  # a section number typed by the user is always a candidate
            named = set(EXPLICIT_SECTION.findall(query))
            extra = np.flatnonzero(np.isin(self.section_ids, list(named))) if named else []
            candidates += [int(i) for i in extra if int(i) not in candidates]
        scores = self.reranker.score(query, [self.texts[i] for i in candidates])
        order = np.argsort(-scores, kind="stable")[:k]
        if trace is not None:
            place = [{int(i): n for n, i in enumerate(r, 1)} for r in (by_words, by_meaning, fused)]
            trace |= {
                "parts": sorted({int(p) for p in self.parts[allowed]}) if not allowed.all() else [],
                "searched": int(allowed.sum()), "of": len(self.chunks), "expanded": query,
                "read": len(candidates),
                "ranks": [{"words": place[0].get(candidates[j]), "meaning": place[1].get(candidates[j]),
                           "fused": place[2].get(candidates[j])} for j in order],
            }  # fmt: skip
        return [Hit(self.chunks[candidates[j]], float(scores[j])) for j in order]
