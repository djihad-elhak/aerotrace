"""Traceability: rule -> requirement -> component, test -> anomaly, read from documents.

Two kinds of link, never mixed:
- written: the document says it ("Verifies SYS-BRK-002", "SRS 1-3 satisfies FR 1"). Plain rules
  read it, so each link can be explained and shown at its page.
- suggested: nobody wrote it, the texts look alike. It is a question to a person, not a link.

Like library.py, this module never filters: it receives only passages that the reader may see.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np

from .index import BM25, CrossEncoder, Encoder
from .library import DEFINITION, PrivateChunk, sentences

KINDS = ("requirement", "test", "anomaly", "component")
TEST = re.compile(r"(?:TST|TEST|TC|TP|VER|VT)\b", re.I)
ANOMALY = re.compile(r"(?:ANO|NCR|ISSUE|BUG|DEF|DR|PR)\b", re.I)
OBLIGATION = re.compile(r"\b(?:shall|must|doit|doivent)\b", re.I)
VERIFIES = re.compile(r"\b(?:verif(?:y|ies|ied)|covers?|v[ée]rifie)\b", re.I)
RAISED = re.compile(r"\b(?:opened|raised|found|detected) (?:by|during|in)\b", re.I)
DERIVES = re.compile(r"\b(?:satisf|deriv|refine|trace[sd]?|parent|allocated|d[ée]coule)\w*", re.I)
RESULT = re.compile(r"(?:results?|verdict|r[ée]sultat)\s*:\s*", re.I)
STATUS = re.compile(r"\bstatus\s*:\s*(open|closed|resolved|fixed)\b", re.I)
PARTS = re.compile(r"^(?:components?|composants?)\s*:", re.I)
DENIED = re.compile(r"\b(?:not|no|never|except|without|pas)\b", re.I)
PASSED = re.compile(r"(?:passed|pass|successful|compliant|conforme)", re.I)
FAILED = re.compile(r"(?:failed|fail|fails|not (?:passed|compliant|met)|non conforme)", re.I)
RULE = re.compile(r"(?:14 CFR|FAR|§{1,2})\s*(?=\d)")
SECTION = re.compile(r"\b(\d{2}\.\d+[a-z]?)((?:\([^)\s]{1,4}\))*)")

DASHED = r"[A-Z]{2,}[A-Z0-9]*(?:[-_][A-Z0-9]+)*[-_]\d+"
SPACED = r"[A-Z]{2,6} \d{1,4}"
REF = re.compile(rf"\b(?:{DASHED}|{SPACED})\b")
RANGES = re.compile(
    rf"\b(?P<a>{DASHED})\s*(?:to|through|–|—)\s*(?P<b>{DASHED})\b"
    r"|\b(?P<p>[A-Z]{2,6}) (?P<n>\d{1,4}(?:\s*(?:[-–,&]|and|to)\s*\d{1,4})+)\b"
)
# "SRS 1-3 >> satisfies FR 1": a sentence about links, not part of the item before it
STATED = re.compile(
    rf"(?P<low>(?:{DASHED}|{SPACED})[\w\s,&–-]*?)\s*(?:>>|→|->)\s*(?:satisf\w+|implement\w*|"
    rf"refines?|covers?|verif\w+)?\s*(?P<high>(?:{DASHED}|{SPACED})(?:\s*(?:[-–,&]|and|to)\s*"
    rf"(?:{DASHED}|{SPACED}|\d{{1,4}}))*)"
)


def _numbers(text: str) -> Iterable[int]:
    for part in re.split(r"\s*(?:,|&|and)\s*", text):
        ends = [int(x) for x in re.findall(r"\d+", part)]
        if len(ends) == 2 and 0 <= ends[1] - ends[0] <= 200:
            yield from range(ends[0], ends[1] + 1)
        else:
            yield from ends


def refs(text: str) -> list[str]:
    """Every identifier in a text, with ranges spelled out: "SRS 1-3" gives SRS 1, SRS 2, SRS 3."""
    found: list[str] = []

    def spell(m: re.Match) -> str:
        if m["p"]:
            found.extend(f"{m['p']} {n}" for n in _numbers(m["n"]))
        else:
            (pa, a), (pb, b) = (re.fullmatch(r"(.*?)(\d+)", m[x]).groups() for x in "ab")
            if pa != pb or not 0 <= int(b) - int(a) <= 200:
                return m[0].replace("–", " ").replace("—", " ")
            found.extend(f"{pa}{n:0{len(a)}d}" for n in range(int(a), int(b) + 1))
        return " "

    rest = RANGES.sub(spell, text)
    return list(dict.fromkeys(found + REF.findall(rest)))


@dataclass
class Item:
    ref: str
    kind: str
    text: str = ""
    name: str = ""  # the document
    document: str = ""
    page: int = 0
    result: str | None = None  # tests: passed, failed, unclear. Anomalies: open, closed, unclear


@dataclass
class Trace:
    items: dict[str, Item] = field(default_factory=dict)
    links: set[tuple[str, str]] = field(default_factory=set)  # (from, to), see `_link`
    rules: dict[str, list[str]] = field(default_factory=dict)  # requirement -> "25.735(b)(1)"
    twice: list[tuple[str, str, int]] = field(default_factory=list)  # ref, document name, page
    missing: list[tuple[str, str]] = field(default_factory=list)  # (item, identifier not found)

    def linked(self, ref: str, kind: str) -> list[str]:
        """Neighbours of one kind, in either direction."""
        near = {b for a, b in self.links if a == ref} | {a for a, b in self.links if b == ref}
        return sorted(x for x in near if self.items[x].kind == kind)


def _kind(ref: str, text: str) -> str | None:
    head = re.split(r"[-_ ]", ref)
    if any(TEST.fullmatch(x) for x in head) or VERIFIES.search(text) and RESULT.search(text):
        return "test"
    if any(ANOMALY.fullmatch(x) for x in head) or RAISED.search(text) and STATUS.search(text):
        return "anomaly"
    return "requirement" if OBLIGATION.search(text) else None


def _result(kind: str, text: str) -> str | None:
    if kind == "anomaly":
        m = STATUS.search(text)
        return "unclear" if not m else "open" if m[1].lower() == "open" else "closed"
    if kind != "test":
        return None
    said = [s.strip(" .") for s in sentences(text)]
    words = [RESULT.sub("", s) for s in said]
    # A verdict standing alone wins: "...Passed." Then one written after "Result:"
    alone = [w for w in words if FAILED.fullmatch(w) or PASSED.fullmatch(w)]
    after = [w for s, w in zip(said, words, strict=True) if s != w]
    for w in [*reversed(alone), *after]:
        bad, good = FAILED.search(w), PASSED.search(w)
        if bad or good:
            return "failed" if bad else "passed"
    return "unclear"


def _join(chunks: Iterable[PrivateChunk]) -> Iterable[tuple[str, PrivateChunk, str]]:
    """(identifier or "", first passage, whole text): a long item can span several passages."""
    ref, first, text = "", None, ""
    for c in chunks:
        m = DEFINITION.match(c.text)
        same = first is not None and (c.document, c.heading) == (first.document, first.heading)
        if m or not same:
            if first:
                yield ref, first, text
            ref = " ".join((m["dashed"] or m["spaced"] or m["bare"]).split()) if m else ""
            first, text = c, c.text[m.end() :] if m else c.text
        else:
            text += " " + c.text
    if first:
        yield ref, first, text


def _series(ref: str) -> str:
    return re.sub(r"\d+$", "", ref)


def build(chunks: Iterable[PrivateChunk]) -> Trace:
    t, blocks, stated = Trace(), [], []
    read = list(_join(chunks))
    # "FR 11 — Iterators can use a pattern": no "shall", but its series is one of requirements
    series = Counter(_series(ref) for ref, _, text in read if ref and _kind(ref, text) == KINDS[0])
    for ref, c, text in read:
        stated += [(refs(m["low"]), refs(m["high"])) for m in STATED.finditer(text)]
        text = " ".join(STATED.sub(" ", text).split())
        kind = ref and (_kind(ref, text) or (KINDS[0] if series[_series(ref)] >= 3 else None))
        if not kind:
            blocks.append((ref, text, None))
            continue
        name = c.cite.rsplit(", p. ", 1)[0]
        if ref in t.items:
            if t.items[ref].text != text:  # the same words in two documents are a quotation
                t.twice.append((ref, name, c.page))
            continue
        t.items[ref] = Item(ref, kind, text, name, c.document, c.page, _result(kind, text))
        blocks.append((ref, text, kind))

    # Components exist because a requirement names them
    for _, text, kind in blocks:
        if kind == "requirement":
            for s in sentences(text):
                if PARTS.match(s):
                    for x in refs(s):
                        t.items.setdefault(x, Item(x, "component"))
    for ref, text, kind in blocks:
        if kind is None and ref in t.items and t.items[ref].kind == "component":
            t.items[ref].text = t.items[ref].text or text
        if kind is None:
            continue
        for s in sentences(text):
            if kind == "requirement" and RULE.search(s):
                cited = [a + b for a, b in SECTION.findall(s[RULE.search(s).start() :])]
                t.rules[ref] = list(dict.fromkeys(t.rules.get(ref, []) + cited))
            if DENIED.search(s) and not RESULT.match(s):
                continue
            for x in refs(s):
                if x == ref:
                    continue
                if x in t.items:
                    if kind != t.items[x].kind or DERIVES.search(s):  # "see SRS 4" is no link
                        _link(t, ref, x)
                elif (kind == "test" and VERIFIES.search(s)) or (
                    kind == "anomaly" and RAISED.search(s)
                ):
                    t.missing.append((ref, x))
    for low, high in stated:
        for a in low:
            for b in high:
                if a in t.items and b in t.items:
                    _link(t, a, b)
                elif a in t.items:
                    t.missing.append((a, b))
    return t


ORDER = {"anomaly": 0, "test": 1, "requirement": 2, "component": 3}


def _link(t: Trace, a: str, b: str) -> None:
    """From the later work to the earlier: anomaly -> test -> requirement -> component."""
    ka, kb = t.items[a].kind, t.items[b].kind
    if {ka, kb} == {"test", "component"}:
        return  # a test names the parts it uses, which says nothing about what it proves
    if ORDER[ka] > ORDER[kb]:
        a, b = b, a
    if (b, a) not in t.links:
        t.links.add((a, b))


def state(t: Trace, ref: str) -> str:
    """What is known about a requirement. The worst news wins."""
    tests = t.linked(ref, "test")
    anomalies = {a for x in [ref, *tests] for a in t.linked(x, "anomaly")}
    results = {t.items[x].result for x in tests}
    if "failed" in results:
        return "failed"
    if any(t.items[a].result != "closed" for a in anomalies):
        return "anomaly"
    if not tests:
        return "untested"
    return "unclear" if "unclear" in results else "verified"


# --- suggestions --------------------------------------------------------------------------------
METHODS = ("words", "meaning", "both", "reader", "all")
CHOSEN = "both"  # the best on one project, then checked on another: eval/run_links.py


def _even(s: np.ndarray) -> np.ndarray:
    return (s - s.mean(1, keepdims=True)) / (s.std(1, keepdims=True) + 1e-9)


def similarity(queries: list[str], targets: list[str], method: str, encoder: Encoder,
               reranker: CrossEncoder | None = None) -> np.ndarray:  # fmt: skip
    """One row per query, one column per target. The reader model is slow and not the best here."""
    scores = []
    if method in ("words", "both", "all"):
        index = BM25(targets)
        scores.append(np.stack([index.scores(q) for q in queries]))
    if method in ("meaning", "both", "all"):
        scores.append(encoder.encode(queries) @ encoder.encode(targets).T)
    if method in ("reader", "all"):
        scores.append(np.stack([reranker.score(q, targets) for q in queries]))
    return scores[0] if len(scores) == 1 else sum(_even(s) for s in scores)
