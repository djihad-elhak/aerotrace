"""Prometheus metrics of the question service, including a drift signal.

Drift: the relevance score of the best passage is compared with the scores of the first question set.
If people start asking about something else, the scores move before anyone complains. The size of
the move is the population stability index: PSI = sum((p - r) * ln(p / r)) over score bins, where
r is the reference share of a bin and p its share among recent questions. Common reading: below
0.1 stable, above 0.25 a clear change.
"""

from __future__ import annotations

import json
import math
from collections import Counter as Count
from collections import deque
from importlib.resources import files

from prometheus_client import Counter, Gauge, Histogram

BINS = (0.25, 3.0, 6.0)  # few bins: with 84 reference scores, more bins would measure noise
WINDOW, ENOUGH = 200, 50

ANSWERS = Counter("aerotrace_answers_total", "Questions by outcome", ["status"])
REJECTED = Counter("aerotrace_claims_rejected_total", "Claims removed by the checks", ["reason"])
KEPT = Counter("aerotrace_claims_kept_total", "Claims shown to the user")
SECONDS = Histogram(
    "aerotrace_step_seconds", "Time per step", ["step"],
    buckets=(0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 40, 80, 160),
)  # fmt: skip
SCORE = Histogram(
    "aerotrace_relevance", "Relevance of the best passage", buckets=(-8, -4, 0.25, 3, 6)
)
PSI = Gauge("aerotrace_relevance_psi", f"Drift of the relevance score, last {WINDOW} questions")
PSI.set(math.nan)  # unknown until enough questions were asked


def shares(scores) -> list[float]:
    """Share of scores per bin. Half a count is added to each bin so that no share is zero."""
    counts = Count(sum(s > b for b in BINS) for s in scores)
    total = len(scores) + 0.5 * (len(BINS) + 1)
    return [(counts[i] + 0.5) / total for i in range(len(BINS) + 1)]


def psi(reference: list[float], recent) -> float:
    return sum((p - r) * math.log(p / r) for r, p in zip(reference, shares(recent), strict=True))


def reason_group(reason: str) -> str:
    """A small fixed set of labels: the raw reasons contain numbers taken from the answers."""
    for start, name in (("number", "number not in source"), ("only", "too few source terms"),
                        ("adds a negation", "added negation"), ("incomplete", "incomplete"),
                        ("true, but", "off topic"), ("cites", "unknown passage")):  # fmt: skip
        if reason.startswith(start):
            return name
    return "other"


class Monitor:
    def __init__(self) -> None:
        raw = (files("aerotrace") / "reference_scores.json").read_text("utf-8")
        self.reference = shares(json.loads(raw)["scores"])
        self.recent: deque[float] = deque(maxlen=WINDOW)

    def observe(self, answer: dict) -> None:
        ANSWERS.labels(answer["status"]).inc()
        KEPT.inc(len(answer["claims"]))
        for c in answer["rejected"]:
            REJECTED.labels(reason_group(c["reason"])).inc()
        for step, seconds in answer["timings"].items():
            SECONDS.labels(step.removesuffix("_s")).observe(seconds)
        if math.isfinite(answer["confidence"]):
            SCORE.observe(answer["confidence"])
            self.recent.append(answer["confidence"])
        if len(self.recent) >= ENOUGH:
            PSI.set(psi(self.reference, self.recent))
