"""Traceability of the documents that a person may read, and nothing about the others."""

from __future__ import annotations

import threading
from collections import OrderedDict

import numpy as np
from aerotrace.trace import CHOSEN, Trace, build, similarity, state
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..assistant import assistant
from ..deps import DB, Access, Researcher, Viewer
from ..library import passages_for
from ..models import TraceDecision
from ..regulations import regulations
from ..security import audit

router = APIRouter(prefix="/api/workspaces/{workspace_id}/trace", tags=["trace"])
SHOWN = 3  # suggestions per test: the right one is among them for 9 tests in 10 (eval/run_links.py)


def _decisions(db: Session, who: Access, t: Trace) -> dict[tuple[str, str], TraceDecision]:
    """Decisions whose two ends this person can see, in the same documents."""
    rows = db.scalars(select(TraceDecision).where(TraceDecision.workspace_id == who.workspace_id))
    here = {(i.document, i.ref) for i in t.items.values()}
    return {(d.test, d.requirement): d for d in rows
            if (d.test_document, d.test) in here
            and (d.requirement_document, d.requirement) in here}  # fmt: skip


def _load(db: Session, who: Access) -> tuple[Trace, dict[tuple[str, str], TraceDecision]]:
    t = build(passages_for(db, who)[0])
    decided = _decisions(db, who, t)
    t.links |= {pair for pair, d in decided.items() if d.confirmed}
    return t, decided


def _exists(rule: str) -> bool:
    section, *path = rule.replace(")", "").split("(")
    s = regulations().sections.get(section)
    # Deeper levels are sometimes written inside a paragraph, so only the first one is certain
    return bool(s) and (not path or any(p.path[:1] == (path[0],) for p in s.paragraphs))


def _orphans(t: Trace) -> list[str]:
    """Tests that name no requirement. One that names an unknown requirement is another problem."""
    named = {a for a, _ in t.missing}
    return [r for r, i in t.items.items()
            if i.kind == "test" and r not in named and not t.linked(r, "requirement")]  # fmt: skip


@router.get("")
def trace(who: Viewer, db: DB) -> dict:
    t, decided = _load(db, who)
    kind = {k: [r for r, i in t.items.items() if i.kind == k] for k in
            ("requirement", "test", "anomaly", "component")}  # fmt: skip
    rules = sorted({x for xs in t.rules.values() for x in xs})
    return {
        "items": [vars(i) for i in t.items.values()],
        "links": sorted(t.links),
        "confirmed": [{"test": a, "requirement": b, "by": d.by, "at": d.at}
                      for (a, b), d in decided.items() if d.confirmed],
        "rules": t.rules,
        "states": {r: state(t, r) for r in kind["requirement"]},
        "gaps": {
            "orphan_tests": _orphans(t),
            "no_component": [r for r in kind["requirement"] if kind["component"]
                             and not t.linked(r, "component")],
            "missing": [{"item": a, "identifier": b} for a, b in dict.fromkeys(t.missing)],
            "twice": [{"identifier": a, "name": n, "page": p} for a, n, p in t.twice],
            "unknown_rules": [x for x in rules if not _exists(x)],
        },
    }  # fmt: skip


class _Texts:
    """Vectors of item texts, so that a page opened again does not wait. Keyed by the text itself."""

    def __init__(self, encoder, size: int = 5000):
        self.encoder, self.size, self.lock = encoder, size, threading.Lock()
        self.kept: OrderedDict[str, np.ndarray] = OrderedDict()

    def encode(self, texts: list[str]) -> np.ndarray:
        with self.lock:
            new = [x for x in dict.fromkeys(texts) if x not in self.kept]
            if new:
                self.kept.update(zip(new, self.encoder.encode(new), strict=True))
            out = np.stack([self.kept[x] for x in texts])
            while len(self.kept) > self.size:
                self.kept.popitem(last=False)
            return out


_texts: dict[int, _Texts] = {}


@router.get("/suggestions")
def suggestions(who: Viewer, db: DB) -> list[dict]:
    """For each test that names no requirement: the requirements it looks like."""
    t, decided = _load(db, who)
    tests = _orphans(t)[:50]
    wanted = [r for r, i in t.items.items() if i.kind == "requirement"]
    if not tests or not wanted:
        return []
    if (a := assistant()) is None:
        raise HTTPException(503, "The search models are not installed on this server.")
    encoder = a.with_model.retriever.encoder
    texts = _texts.setdefault(id(encoder), _Texts(encoder))
    scores = similarity(
        [t.items[x].text for x in tests], [t.items[x].text for x in wanted], CHOSEN, texts
    )
    out = []
    for test, row in zip(tests, scores, strict=True):
        order = [wanted[j] for j in np.argsort(-row, kind="stable")]
        left = [r for r in order if (test, r) not in decided]
        out.append({"test": test, "requirements": left[:SHOWN]})
    return out


class Decision(BaseModel):
    test: str = Field(max_length=60)
    requirement: str = Field(max_length=60)
    confirmed: bool | None  # None takes the decision back


@router.post("/decisions")
def decide(body: Decision, who: Researcher, request: Request, db: DB) -> dict:
    t, decided = _load(db, who)
    a, b = t.items.get(body.test), t.items.get(body.requirement)
    if not (a and b and a.kind == "test" and b.kind == "requirement"):
        raise HTTPException(404, "This test or this requirement is not in your documents.")
    pair = (a.ref, b.ref)
    old = decided.get(pair)
    if old is None and pair in t.links:
        raise HTTPException(409, "The documents already state this link.")
    if old:
        db.delete(old)
        db.flush()
    if body.confirmed is not None:
        db.add(TraceDecision(workspace_id=who.workspace_id, test_document=a.document, test=a.ref,
                             requirement_document=b.document, requirement=b.ref,
                             confirmed=body.confirmed, by=who.user.name))  # fmt: skip
    # Identifiers of a private document stay out of the log, which owners read
    did = {True: "confirmed", False: "rejected", None: "taken back"}[body.confirmed]
    audit(
        db, request, who.user.email, "trace.decided", f"a suggested link, {did}", who.workspace_id
    )
    db.commit()
    return {"ok": True}
