"""Deterministic checks applied to every generated claim before the user sees it.

A claim is kept only if (1) its source exists, (2) it is a finished statement, (3) every number
it states appears in the cited passage, (4) enough of its content words come from that passage,
and (5) it does not add a negation. No model is involved, so each decision can be explained and
replayed. Whether the claim answers the question is a separate check (pipeline.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .index import tokenize

UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"]  # fmt: skip
NUMBER_WORDS = {w: str(i) for i, w in enumerate(UNITS)} | {
    "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "ninety": "90",
}  # fmt: skip
NEGATION = re.compile(r"\b(not|no|never|nor|neither|without|cannot|except|unless|prohibited)\b")


def normalize(text: str) -> str:
    """Lower-case, unify dashes, spell numbers as digits, remove thousands separators."""
    t = text.lower().replace("−", "-").replace("–", "-").replace("—", " ")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    t = re.sub(r"\bone hundred percent\b", "100 percent", t)
    t = re.sub(r"[a-z]+", lambda m: NUMBER_WORDS.get(m[0], m[0]), t)
    t = re.sub(r"(?<=\w)-(?=\w)", " ", t)
    return re.sub(r"\s+", " ", t)


def numbers(text: str) -> set[str]:
    """Numeric values stated in a text, without paragraph labels and section numbers."""
    t = re.sub(r"§+\s*[\d.]+[a-z]?", " ", text)
    t = re.sub(r"\(\s*(?:\d{1,2}|[a-zA-Z]{1,4})\s*\)", " ", t)
    found = re.findall(r"\d+(?:\.\d+)?(?:/\d+)?", normalize(t))
    return {f.rstrip("0").rstrip(".") if "." in f else f for f in found}


# A sentence does not end with one of these
HANGING = re.compile(r"\b(?:is|are|be|was|were|the|a|an|of|to|than|at|and|or|must|shall|may|with|for|in|on|by|from|that|which|if|when)\s*$", re.I)  # fmt: skip


def finish(claim: str, source: str) -> str:
    """A model sometimes stops in the middle of a sentence that it is copying. When the claim is the
    beginning of a sentence of its own source, the rest is taken from there, word for word."""
    claim = claim.strip()
    if re.search(r"[.!?][)\"”’']?$", claim) or len(claim) < 40:
        return claim
    # Compare without spaces: the same slip also loses some
    places = [i for i, c in enumerate(source) if not c.isspace()]
    begun = re.sub(r"\s", "", claim).lower()
    at = "".join(source[i] for i in places).lower().find(begun)
    if at < 0:
        return claim
    end = re.compile(r"[.;](?=\s|$)").search(source, places[at + len(begun) - 1])
    text = " ".join(source[places[at] : end.start() if end else len(source)].split())
    return text + "." if len(text) <= 600 else claim


@dataclass(frozen=True)
class Verdict:
    supported: bool
    reason: str
    support: float


def check_claim(claim: str, source: str | None, min_support: float) -> Verdict:
    if source is None:
        return Verdict(False, "cites a passage that was not provided", 0.0)
    words = {w for w in tokenize(normalize(claim)) if not w.replace(".", "").isdigit()}
    if not words:
        return Verdict(False, "empty claim", 0.0)
    if (
        re.search(r"(?:[—:-]|\.\.\.|…)\s*$", claim)
        or re.match(r"S\d+\b", claim.strip())
        or HANGING.search(claim)
    ):
        return Verdict(False, "incomplete statement", 0.0)
    source_norm = normalize(source)
    support = len(words & set(tokenize(source_norm))) / len(words)
    # "one" is mostly a pronoun; do not treat it as a stated value.
    extra = numbers(claim) - numbers(source) - {"1"}
    if extra:
        return Verdict(False, f"number not in source: {', '.join(sorted(extra))}", support)
    if support < min_support:
        return Verdict(False, f"only {support:.0%} of its terms are in the source", support)
    if NEGATION.search(claim.lower()) and not NEGATION.search(source_norm):
        return Verdict(False, "adds a negation that is not in the source", support)
    return Verdict(True, "supported", support)
