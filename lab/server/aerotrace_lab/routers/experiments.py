"""Experiments, result import, comparison and human review."""

from __future__ import annotations

import csv
import hashlib
import io
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload

from .. import stats
from ..db import now
from ..deps import DB, Access, Researcher, TokenAccess, Viewer, owned
from ..importer import ImportProblem, parse, score
from ..models import Experiment, Question, QuestionSet, Review, Run, RunItem
from ..security import audit
from ..settings import get_settings

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["experiments"])
ingest = APIRouter(prefix="/api/ingest", tags=["ingest"])


class ExperimentIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    hypothesis: str = Field(default="", max_length=4000)
    question_set_id: str = Field(max_length=36)
    split: str = Field(max_length=20)
    model: str = Field(min_length=1, max_length=120)
    systems: list[Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[\w+.\- ]+$")]] = (
        Field(min_length=1, max_length=12)
    )
    config: dict[Annotated[str, Field(max_length=60)], str | int | float | bool] = Field(
        default={}, max_length=40
    )

    @field_validator("systems")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("each system can appear only once")
        return v

    @field_validator("config")
    @classmethod
    def _short(cls, v: dict) -> dict:
        if any(isinstance(x, str) and len(x) > 500 for x in v.values()):
            raise ValueError("a setting is limited to 500 characters")
        return v


class Notes(BaseModel):
    hypothesis: str | None = Field(default=None, max_length=4000)
    conclusion: str | None = Field(default=None, max_length=8000)


def _run(r: Run) -> dict:
    return {
        "id": r.id,
        "system": r.system,
        "status": r.status,
        "metrics": r.metrics,
        "reported_model": r.reported_model,
        "completed_at": r.completed_at,
    }


def _experiment(e: Experiment) -> dict:
    return {
        "id": e.id, "name": e.name, "model": e.model, "split": e.split, "created_at": e.created_at,
        "created_by": e.creator.name if e.creator else "Former member",
        "question_set": {"id": e.question_set_id, "name": e.question_set.name},
        "runs": [_run(r) for r in e.runs],
    }  # fmt: skip


@router.get("/experiments")
def list_experiments(a: Viewer, db: DB) -> list[dict]:
    q = (select(Experiment).where(Experiment.workspace_id == a.workspace_id)
         .options(selectinload(Experiment.runs), joinedload(Experiment.question_set), joinedload(Experiment.creator))
         .order_by(Experiment.created_at.desc()))  # fmt: skip
    return [_experiment(e) for e in db.scalars(q)]


@router.post("/experiments", status_code=201)
def create_experiment(body: ExperimentIn, a: Researcher, request: Request, db: DB) -> dict:
    owned(db, QuestionSet, body.question_set_id, a.workspace_id)
    s = db.scalar(
        select(QuestionSet).where(QuestionSet.id == body.question_set_id).with_for_update()
    )
    if not db.scalar(
        select(func.count()).where(Question.question_set_id == s.id, Question.split == body.split)
    ):
        raise HTTPException(422, f"The set has no question in the “{body.split}” split.")
    s.locked_at = s.locked_at or now()
    e = Experiment(workspace_id=a.workspace_id, created_by=a.user.id, name=body.name.strip(), hypothesis=body.hypothesis.strip(),
                   question_set_id=s.id, split=body.split, model=body.model.strip(), config=body.config,
                   runs=[Run(system=x, position=i) for i, x in enumerate(body.systems)])  # fmt: skip
    db.add(e)
    audit(db, request, a.user.email, "experiment.created", e.name, a.workspace_id)
    db.commit()
    return {"id": e.id}


@router.get("/experiments/{experiment_id}")
def read_experiment(experiment_id: str, a: Viewer, db: DB) -> dict:
    e = owned(db, Experiment, experiment_id, a.workspace_id)
    return _experiment(e) | {"hypothesis": e.hypothesis, "conclusion": e.conclusion, "config": e.config,
                             "questions": _question_count(db, e)}  # fmt: skip


def _question_count(db, e: Experiment) -> int:
    return db.scalar(
        select(func.count()).where(
            Question.question_set_id == e.question_set_id, Question.split == e.split
        )
    )


@router.patch("/experiments/{experiment_id}")
def edit_notes(experiment_id: str, body: Notes, a: Researcher, request: Request, db: DB) -> dict:
    e = owned(db, Experiment, experiment_id, a.workspace_id)
    if body.hypothesis is not None and body.hypothesis != e.hypothesis:
        if any(r.status == "complete" for r in e.runs):
            raise HTTPException(
                409, "Results have arrived, so the hypothesis can no longer change."
            )
        e.hypothesis = body.hypothesis.strip()
    if body.conclusion is not None:
        e.conclusion = body.conclusion.strip()
    audit(db, request, a.user.email, "experiment.notes_changed", e.name, a.workspace_id)
    db.commit()
    return {"hypothesis": e.hypothesis, "conclusion": e.conclusion}


@router.delete("/experiments/{experiment_id}", status_code=204)
def delete_experiment(experiment_id: str, a: Researcher, request: Request, db: DB) -> None:
    e = owned(db, Experiment, experiment_id, a.workspace_id)
    if a.role != "owner" and (
        e.created_by != a.user.id or any(r.status == "complete" for r in e.runs)
    ):
        raise HTTPException(
            403,
            "Only an owner can delete an experiment that has results or belongs to someone else.",
        )
    audit(db, request, a.user.email, "experiment.deleted", e.name, a.workspace_id)
    db.delete(e)
    db.commit()


@router.get("/experiments/{experiment_id}/pack")
def run_pack(experiment_id: str, a: Viewer, db: DB) -> dict:
    """What the notebook needs. Key facts and expected citations are deliberately left out."""
    e = owned(db, Experiment, experiment_id, a.workspace_id)
    qs = db.scalars(select(Question).where(Question.question_set_id == e.question_set_id, Question.split == e.split)
                    .order_by(Question.key))  # fmt: skip
    return {
        "format": "aerotrace-pack/1", "experiment_id": e.id, "name": e.name, "model": e.model, "config": e.config,
        "systems": [r.system for r in e.runs if r.status == "awaiting"],
        "questions": [{"id": q.key, "question": q.text} for q in qs],
        "upload_to": f"{get_settings().public_url}/api/ingest/experiments/{e.id}/results",
    }  # fmt: skip


def _cell(value: Any) -> Any:
    """Spreadsheets run text that starts with these characters as a formula."""
    return (
        "'" + value
        if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r")
        else value
    )


@router.get("/experiments/{experiment_id}/results.csv")
def results_csv(experiment_id: str, a: Viewer, db: DB) -> Response:
    e = owned(db, Experiment, experiment_id, a.workspace_id)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(
        [
            "question",
            "text",
            "expected_source",
            "system",
            "model",
            "outcome",
            "answer",
            "latency_ms",
            "human_verdicts",
        ]
    )
    for r in e.runs:
        verdicts: dict[str, list[str]] = {}
        for rv in db.scalars(select(Review).join(RunItem).where(RunItem.run_id == r.id)):
            verdicts.setdefault(rv.run_item_id, []).append(rv.verdict)
        for i in db.scalars(select(RunItem).join(Question).where(RunItem.run_id == r.id)
                            .options(joinedload(RunItem.question)).order_by(Question.key)):  # fmt: skip
            q = i.question
            w.writerow([_cell(x) for x in (q.key, q.text, q.citation or "", r.system, r.reported_model or "", _outcome(i),
                                           i.answer, i.latency_ms, "; ".join(verdicts.get(i.id, [])))])  # fmt: skip
    # The byte order mark makes Excel read accents correctly.
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="results-{e.id[:8]}.csv"'})  # fmt: skip


@router.get("/experiments/{experiment_id}/outcomes")
def outcomes(experiment_id: str, a: Viewer, db: DB) -> dict:
    """Every outcome of every system, for the map on the experiment page."""
    e = owned(db, Experiment, experiment_id, a.workspace_id)
    table: dict[str, dict] = {}
    for r in e.runs:
        for i in db.scalars(
            select(RunItem).where(RunItem.run_id == r.id).options(joinedload(RunItem.question))
        ):
            q = i.question
            row = table.setdefault(
                q.key,
                {
                    "key": q.key,
                    "question": q.text,
                    "answerable": q.citation is not None,
                    "outcomes": {},
                },
            )
            row["outcomes"][r.id] = _outcome(i)
    return {"rows": [table[k] for k in sorted(table)]}


# --- results -------------------------------------------------------------------------------


async def _read_limited(request: Request) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    body = bytearray()
    async for part in request.stream():  # stop reading at the limit, whatever Content-Length says
        body += part
        if len(body) > limit:
            raise HTTPException(413, f"The file is larger than {get_settings().max_upload_mb} MB.")
    if not body:
        raise HTTPException(422, "The file is empty.")
    return bytes(body)


def _import(db, request: Request, a: Access, experiment_id: str, raw: bytes, via: str) -> dict:
    e = owned(db, Experiment, experiment_id, a.workspace_id)
    # Lock the runs: two uploads at once must not both succeed.
    runs = {
        r.system: r
        for r in db.scalars(select(Run).where(Run.experiment_id == e.id).with_for_update())
    }
    try:
        file = parse(raw, get_settings().max_items_per_import)
        questions = {q.key: q for q in db.scalars(select(Question).where(
            Question.question_set_id == e.question_set_id, Question.split == e.split))}  # fmt: skip
        names = [s.system for s in file.systems]
        if len(set(names)) != len(names):
            raise ImportProblem("The file contains the same system twice.")
        chosen = [s for s in file.systems if s.system in runs]
        if not chosen:
            raise ImportProblem(f"The file has no planned system. Expected: {', '.join(runs)}.")
        if done := [s.system for s in chosen if runs[s.system].status == "complete"]:
            raise HTTPException(
                409,
                f"Results already exist for {', '.join(done)}. Duplicate the experiment to run it again.",
            )
        for s in chosen:
            _store(db, runs[s.system], s, questions, hashlib.sha256(raw).hexdigest(), file.model)
    except ImportProblem as err:
        raise HTTPException(422, str(err)) from err
    audit(db, request, a.user.email, "results.imported",
          f"{e.name}: {', '.join(s.system for s in chosen)} ({via})", a.workspace_id)  # fmt: skip
    db.commit()
    return {
        "imported": [s.system for s in chosen],
        "ignored": [n for n in names if n not in runs],
        "still_awaiting": [r.system for r in runs.values() if r.status == "awaiting"],
        "model_in_file": file.model,
        "model_matches": file.model.strip().lower() == e.model.strip().lower(),
    }


def _store(db, run: Run, result, questions: dict[str, Question], sha: str, model: str) -> None:
    keys = [i.question for i in result.items]
    if len(set(keys)) != len(keys):
        raise ImportProblem(f"{result.system}: the same question appears twice.")
    if unknown := set(keys) - set(questions):
        raise ImportProblem(
            f"{result.system}: question {sorted(unknown)[0]} is not in this experiment."
        )
    if missing := set(questions) - set(keys):
        raise ImportProblem(
            f"{result.system}: {len(missing)} question(s) have no answer, for example {sorted(missing)[0]}."
        )
    rows = []
    for i in result.items:
        q = questions[i.question]
        answerable = q.citation is not None
        correct: bool | None = None
        if answerable:
            correct = i.answered and (score(i.answer, q.facts) if i.correct is None else i.correct)
        db.add(RunItem(run_id=run.id, question_id=q.id, answered=i.answered, correct=correct, answer=i.answer,
                       claims=[c.model_dump() for c in i.claims], latency_ms=i.latency_ms))  # fmt: skip
        rows.append(
            {
                "answerable": answerable,
                "answered": i.answered,
                "correct": correct,
                "latency_ms": i.latency_ms,
            }
        )
    run.reported_model = model
    run.metrics, run.status, run.completed_at, run.file_sha256 = (
        stats.summarize(rows),
        "complete",
        now(),
        sha,
    )


@router.post("/experiments/{experiment_id}/results")
async def upload_results(experiment_id: str, a: Researcher, request: Request, db: DB) -> dict:
    raw = await _read_limited(request)
    return await run_in_threadpool(_import, db, request, a, experiment_id, raw, "web")


@ingest.post("/experiments/{experiment_id}/results")
async def push_results(experiment_id: str, a: TokenAccess, request: Request, db: DB) -> dict:
    """For notebooks: Authorization: Bearer atl_..."""
    raw = await _read_limited(request)
    return await run_in_threadpool(_import, db, request, a, experiment_id, raw, "API token")


# --- analysis ------------------------------------------------------------------------------


def _load_run(db, run_id: str, workspace_id: str, complete: bool = True) -> Run:
    r = db.scalar(select(Run).join(Experiment).where(Run.id == run_id, Experiment.workspace_id == workspace_id)
                  .options(joinedload(Run.experiment).joinedload(Experiment.question_set)))  # fmt: skip
    if r is None:
        raise HTTPException(404, "Run not found in this workspace.")
    if complete and r.status != "complete":
        raise HTTPException(409, "This run has no results yet.")
    return r


def _label(r: Run) -> dict:
    return _run(r) | {"experiment": {"id": r.experiment.id, "name": r.experiment.name}, "model": r.experiment.model,
                      "split": r.experiment.split,
                      "question_set": {"id": r.experiment.question_set_id, "name": r.experiment.question_set.name}}  # fmt: skip


@router.get("/runs")
def list_runs(a: Viewer, db: DB) -> list[dict]:
    q = (select(Run).join(Experiment).where(Experiment.workspace_id == a.workspace_id, Run.status == "complete")
         .options(joinedload(Run.experiment).joinedload(Experiment.question_set))
         .order_by(Experiment.created_at.desc(), Run.position))  # fmt: skip
    return [_label(r) for r in db.scalars(q)]


def _outcome(i: RunItem) -> str:
    if i.question.citation is None:
        return "false_answer" if i.answered else "refused"
    return "correct" if i.correct else "wrong" if i.answered else "missed"


@router.get("/runs/{run_id}")
def read_run(run_id: str, a: Viewer, db: DB) -> dict:
    r = _load_run(db, run_id, a.workspace_id)
    items = db.scalars(select(RunItem).join(Question).where(RunItem.run_id == r.id)
                       .options(joinedload(RunItem.question)).order_by(Question.key)).all()  # fmt: skip
    reviews: dict[str, list[Review]] = {}
    for rv in db.scalars(
        select(Review).join(RunItem).where(RunItem.run_id == r.id).options(joinedload(Review.user))
    ):
        reviews.setdefault(rv.run_item_id, []).append(rv)
    pairs = [(bool(i.correct), rv.verdict == "correct") for i in items if i.correct is not None
             for rv in reviews.get(i.id, []) if rv.verdict != "unsure"]  # fmt: skip
    return _label(r) | {
        "agreement": {"judged": len(pairs), "same": sum(x == y for x, y in pairs), "kappa": stats.kappa(pairs)},
        "items": [
            {"id": i.id, "key": i.question.key, "question": i.question.text, "citation": i.question.citation,
             "facts": i.question.facts, "outcome": _outcome(i), "answer": i.answer, "claims": i.claims,
             "latency_ms": i.latency_ms,
             "reviews": [{"by": x.user.name, "mine": x.user_id == a.user.id, "verdict": x.verdict, "note": x.note}
                         for x in reviews.get(i.id, [])]}
            for i in items
        ],
    }  # fmt: skip


@router.get("/compare")
def compare(
    a: Viewer, db: DB, run: Annotated[list[str], Query(min_length=2, max_length=5)]
) -> dict:
    """The first run is the baseline. Only runs that answered the same questions can be compared."""
    if len(set(run)) != len(run):
        raise HTTPException(422, "Choose different runs.")
    runs = [_load_run(db, x, a.workspace_id) for x in run]
    if len({(r.experiment.question_set_id, r.experiment.split) for r in runs}) != 1:
        raise HTTPException(
            422, "These runs used different questions, so a comparison would be meaningless."
        )
    table: dict[str, dict] = {}
    for r in runs:
        for i in db.scalars(
            select(RunItem).where(RunItem.run_id == r.id).options(joinedload(RunItem.question))
        ):
            row = table.setdefault(i.question.key, {"key": i.question.key, "question": i.question.text,
                                                    "citation": i.question.citation, "cells": []})  # fmt: skip
            row["cells"].append({"outcome": _outcome(i), "answer": i.answer[:600]})
    rows = [table[k] for k in sorted(table)]

    def good(j: int, answerable: bool) -> list[bool]:
        return [
            r["cells"][j]["outcome"] in ("correct", "refused")
            for r in rows
            if (r["citation"] is not None) == answerable
        ]

    def against(j: int, answerable: bool) -> dict | None:
        base, other = good(0, answerable), good(j, answerable)
        return stats.paired(base, other) if base else None

    return {
        "runs": [_label(r) for r in runs],
        "differences": [None] + [{"correct": against(j, True), "refused": against(j, False)} for j in range(1, len(runs))],
        "rows": rows,
    }  # fmt: skip


# --- blind review --------------------------------------------------------------------------


@router.get("/runs/{run_id}/review")
def next_to_review(run_id: str, a: Researcher, db: DB) -> dict:
    """The next answer to judge. The system name, automatic score and other verdicts stay hidden."""
    r = _load_run(db, run_id, a.workspace_id)
    base = select(RunItem).join(Question).where(RunItem.run_id == r.id, RunItem.answered.is_(True),
                                                RunItem.answer != "", Question.citation.is_not(None))  # fmt: skip
    mine = select(Review.run_item_id).where(Review.user_id == a.user.id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    left = db.scalar(
        select(func.count()).select_from(base.where(RunItem.id.not_in(mine)).subquery())
    )
    # The random identifier gives a fixed order unrelated to the order of the questions.
    i = db.scalar(base.where(RunItem.id.not_in(mine)).order_by(RunItem.id).limit(1))
    item = i and {
        "id": i.id,
        "question": i.question.text,
        "citation": i.question.citation,
        "answer": i.answer,
    }
    return {"total": total, "done": total - left, "item": item}


class ReviewIn(BaseModel):
    verdict: Literal["correct", "partial", "incorrect", "unsure"]
    note: str = Field(default="", max_length=2000)


@router.put("/items/{item_id}/review")
def save_review(item_id: str, body: ReviewIn, a: Researcher, db: DB) -> dict[str, Any]:
    i = db.scalar(select(RunItem).join(Run).join(Experiment).where(RunItem.id == item_id,
                                                                   Experiment.workspace_id == a.workspace_id))  # fmt: skip
    if i is None:
        raise HTTPException(404, "Answer not found in this workspace.")
    rv = db.scalar(select(Review).where(Review.run_item_id == i.id, Review.user_id == a.user.id))
    if rv is None:
        rv = Review(run_item_id=i.id, user_id=a.user.id)
        db.add(rv)
    rv.verdict, rv.note = body.verdict, body.note.strip()
    try:
        db.commit()
    except IntegrityError as e:
        raise HTTPException(409, "This review was just saved from another tab.") from e
    return {"verdict": rv.verdict, "note": rv.note}
