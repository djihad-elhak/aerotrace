"""Bring in a new version of the regulations, safely.

fetch -> compare -> check -> publish. Each step is a plain function that can be run again without
harm, so the same code works from the command line, a test or Airflow (ops/airflow).

A version lives in its own folder and `current` is a link to the one in use. Publishing replaces
the link in one step: a reader sees the old text or the new one, never a mixture.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

from .config import PART_NAMES, Settings
from .impact import ImpactAnalyzer
from .parsing import Section, load_corpus
from .verify import numbers

SOURCE = "https://github.com/xerj-org/corpus-ecfr-title-14"
MAX_LOSS = 0.02  # more sections than this disappearing at once is an error, not an amendment
KEEP = 3


def fetch(store: Path, source: str = SOURCE) -> str:
    """Download the newest text. Returns the version, which is the commit of the source."""
    repo = store / "source"
    git = ["git", "-C", str(repo)]
    if not (repo / ".git").exists():
        repo.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "fetch", "-q", "--depth", "1", source, "HEAD"], check=True, timeout=600)
    subprocess.run([*git, "checkout", "-q", "--force", "FETCH_HEAD"], check=True)
    version = subprocess.run([*git, "rev-parse", "--short=12", "HEAD"], check=True, text=True,
                             capture_output=True).stdout.strip()  # fmt: skip
    target = store / "versions" / version
    if not target.exists():
        partial = target.with_suffix(".partial")
        shutil.rmtree(partial, ignore_errors=True)
        for part in PART_NAMES:
            shutil.copytree(repo / "parts" / f"part-{part}", partial / f"part-{part}")
        partial.rename(target)
    return version


def current(store: Path) -> Path | None:
    link = store / "current"
    return link.resolve() if link.exists() else None


def compare(old: dict[str, Section], new: dict[str, Section]) -> dict:
    """What changed, and for each change what else refers to it."""
    graph = ImpactAnalyzer(new).graph
    changed = []
    for sid in sorted(old.keys() & new.keys()):
        if old[sid].text != new[sid].text:
            before, after = numbers(old[sid].text), numbers(new[sid].text)
            changed.append({
                "section": sid, "title": new[sid].title,
                "numbers_removed": sorted(before - after), "numbers_added": sorted(after - before),
                "cited_by": sorted({e.source for e in graph.dependants(sid)}),
            })  # fmt: skip
    return {"added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()),
            "changed": changed}  # fmt: skip


def check(old: dict[str, Section], new: dict[str, Section]) -> list[str]:
    """Reasons not to publish. An empty list means the text looks complete."""
    problems = []
    lost = len(old.keys() - new.keys())
    if old and lost > MAX_LOSS * len(old):
        problems.append(f"{lost} of {len(old)} sections disappeared")
    if missing := [p for p in PART_NAMES if not any(s.part == p for s in new.values())]:
        problems.append(f"no section left in part {', '.join(map(str, missing))}")
    if empty := [s.id for s in new.values() if not re.search(r"\w", s.text)]:
        problems.append(f"empty sections: {', '.join(empty[:5])}")
    return problems


def build_index(folder: Path) -> int:
    """Compute the embeddings now, so the service starts fast after publishing."""
    from .retrieve import Retriever

    cfg = replace(Settings(), corpus_dir=folder)
    return len(Retriever(load_corpus(folder), cfg).chunks)


def publish(store: Path, version: str, report: dict) -> Path:
    target = store / "versions" / version
    (target / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    link, fresh = store / "current", store / "current.new"
    fresh.unlink(missing_ok=True)
    fresh.symlink_to(target.relative_to(store))
    os.replace(fresh, link)
    versions = sorted((store / "versions").iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in [v for v in versions if v.resolve() != target.resolve()][KEEP - 1 :]:
        shutil.rmtree(old)
    return link


def rollback(store: Path, version: str) -> None:
    target = store / "versions" / version
    if not target.exists():
        raise FileNotFoundError(f"Version {version} is not in the store")
    fresh = store / "current.new"
    fresh.unlink(missing_ok=True)
    fresh.symlink_to(target.relative_to(store))
    os.replace(fresh, store / "current")
