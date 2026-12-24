"""Statistics shown to researchers. Pure functions."""

from __future__ import annotations

from math import comb, sqrt
from statistics import median

import numpy as np

Z = 1.959964


def wilson(k: int, n: int) -> dict | None:
    """Proportion with a 95% Wilson interval. Unlike the bootstrap, 0 of 20 is not "0 to 0"."""
    if n == 0:
        return None
    p, z2 = k / n, Z * Z
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z * sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return {"k": k, "n": n, "value": p, "low": max(0.0, centre - half) if k else 0.0,
            "high": min(1.0, centre + half) if k < n else 1.0}  # fmt: skip


def summarize(rows: list[dict]) -> dict:
    """rows: {answerable, answered, correct, latency_ms}"""
    pos = [r for r in rows if r["answerable"]]
    neg = [r for r in rows if not r["answerable"]]
    lat = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    return {
        "correct": wilson(sum(bool(r["correct"]) for r in pos), len(pos)),
        "wrong": wilson(sum(r["answered"] and not r["correct"] for r in pos), len(pos)),
        "missed": wilson(sum(not r["answered"] for r in pos), len(pos)),
        "false_answers": wilson(sum(r["answered"] for r in neg), len(neg)),
        "latency_ms": median(lat) if lat else None,
    }


def paired(a: list[bool], b: list[bool], draws: int = 4000) -> dict:
    """Compare b with a on the same questions: difference, 95% bootstrap interval, McNemar test."""
    x = np.array(b, float) - np.array(a, float)
    gained, lost = int((x > 0).sum()), int((x < 0).sum())
    boot = np.random.default_rng(0).choice(x, (draws, len(x))).mean(1)
    m = gained + lost
    tail = sum(comb(m, i) for i in range(min(gained, lost) + 1)) / 2**m
    return {
        "difference": float(x.mean()),
        "low": float(np.percentile(boot, 2.5)),
        "high": float(np.percentile(boot, 97.5)),
        "gained": gained,
        "lost": lost,
        "p_value": min(1.0, 2 * tail) if m else 1.0,
    }


def kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    """Cohen's kappa between the automatic score and a human verdict."""
    n = len(pairs)
    if n < 2:
        return None
    agree = sum(x == y for x, y in pairs) / n
    px, py = (sum(p[i] for p in pairs) / n for i in (0, 1))
    chance = px * py + (1 - px) * (1 - py)
    return None if chance == 1 else (agree - chance) / (1 - chance)
