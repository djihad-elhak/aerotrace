"""Shared evaluation helpers."""

import json
import re
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent


def load(split: str) -> list[dict]:
    items = [json.loads(x) for x in (HERE / "questions.jsonl").read_text("utf-8").splitlines()]
    return [i for i in items if i["split"] == split]


def gold_path(cite: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\(([^)]+)\)", cite))


def covers(chunk, item: dict) -> bool:
    """True if the chunk contains the gold paragraph (not only the right section)."""
    if chunk.section != item["section"]:
        return False
    want = gold_path(item["gold"])
    return any(p[: len(want)] == want for p in chunk.paths) or not want


def bootstrap(values, n: int = 5000, seed: int = 0) -> tuple[float, float, float]:
    v = np.asarray(values, dtype=float)
    means = np.random.default_rng(seed).choice(v, (n, len(v))).mean(1)
    return float(v.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def save(name: str, data: dict) -> None:
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / name).write_text(json.dumps(data, indent=1), encoding="utf-8")
