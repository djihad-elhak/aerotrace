"""Ask, compare and agent. Answers come as one JSON object per line, as soon as each step is done."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import timedelta
from typing import Literal

from aerotrace.llm import Unavailable
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..assistant import AGENT_CALLS, Assistant, Busy, assistant, line
from ..db import get_engine, now
from ..deps import DB, Access, Researcher, Viewer, owned
from ..library import indexes, may_send
from ..models import AgentReport, AssistantUse
from ..security import audit, client_address, digest
from ..settings import get_settings

log = logging.getLogger("aerotrace_lab")
router = APIRouter(prefix="/api/workspaces/{workspace_id}/assistant", tags=["assistant"])
DAY = timedelta(days=1)


class Turn(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=3000)


class Text(BaseModel):
    @field_validator("question", "task", check_fields=False)
    @classmethod
    def _words(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("Write a full question.")
        return v


class Ask(Text):
    question: str = Field(max_length=500)
    history: list[Turn] = Field(default=[], max_length=4)
    compare: bool = False
    scope: Literal["rules", "documents", "both"] = "rules"


class Task(Text):
    task: str = Field(max_length=500)


def _ready() -> Assistant:
    if (a := assistant()) is None:
        raise HTTPException(503, "The assistant is not installed on this server.")
    return a


def _key(who: Access, request: Request) -> str:
    """In the public demo everyone is the same guest, so the address counts, never in clear."""
    cfg = get_settings()
    if cfg.demo:
        return "visitor:" + digest(f"{cfg.secret_key}|{client_address(request)}")
    return f"user:{who.user.id}"


def _left(db: Session, key: str) -> int:
    cfg = get_settings()

    def used(*where) -> int:
        q = select(func.coalesce(func.sum(AssistantUse.calls), 0))
        return db.scalar(q.where(AssistantUse.at >= now() - DAY, *where))

    return max(0, min(cfg.ai_calls_per_day - used(),
                      cfg.ai_calls_per_person - used(AssistantUse.key == key)))  # fmt: skip


def _spend(db: Session, key: str, calls: int) -> bool:
    if _left(db, key) < calls:
        return False
    db.execute(delete(AssistantUse).where(AssistantUse.at < now() - 2 * DAY))
    db.add(AssistantUse(key=key, calls=calls))
    db.commit()
    return True


def _stream(events: Iterator) -> StreamingResponse:
    def lines():
        try:
            for name, value in events:
                yield line(name, value)
        except Busy:
            yield line("error", "Many people are asking right now. Try again in a minute.")
        except Unavailable:
            yield line(
                "error", "The language model does not answer right now. Try again in a minute."
            )
        except Exception:
            log.exception("The assistant failed")
            yield line("error", "Something went wrong on the server. Try again.")

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no"})  # fmt: skip


@router.get("")
def about(who: Viewer, request: Request, db: DB) -> dict:
    a = assistant()
    if a is None:
        return {"available": False, "model": None, "sent_to": [], "calls_left": 0, "agent_calls": 0}
    left = _left(db, _key(who, request))
    return a.info() | {
        "available": True,
        "private_to_model": may_send(a.llm),
        "offline": get_settings().offline,
        "calls_left": left,
        "agent_calls": AGENT_CALLS,
    }


@router.post("/ask")
def ask(body: Ask, who: Viewer, request: Request, db: DB) -> StreamingResponse:
    a = _ready()
    if (
        body.scope == "rules"
        and not body.history
        and (known := a.recall(body.question, body.compare))
    ):
        return _stream(iter(known))
    private = None
    if body.scope != "rules" and (private := indexes.for_reader(db, who)) is None:
        raise HTTPException(422, "You have no document to search. Choose the regulations.")
    kept_inside = private is not None and not may_send(a.llm)
    calls = 1 + bool(body.history) + 2 * body.compare
    use_model = bool(a.llm) and not kept_inside and _spend(db, _key(who, request), calls)
    history = [t.model_dump() for t in body.history]
    events = a.ask(body.question, history, body.compare, use_model,
                   body.scope != "documents", private)  # fmt: skip

    def told():
        if kept_inside:
            yield (
                "limit",
                "The language model is outside this network, so your documents and this question "
                "were not sent to it. You get the closest passage instead.",
            )
        elif a.llm and not use_model:
            yield (
                "limit",
                "Today's limit for the language model is reached. The search still works.",
            )
        yield from events

    return _stream(told())


@router.post("/agent")
def agent(body: Task, who: Viewer, request: Request, db: DB) -> StreamingResponse:
    a = _ready()
    if not a.llm:
        raise HTTPException(503, "The agent needs a language model, and none is connected.")
    if not _spend(db, _key(who, request), AGENT_CALLS):
        raise HTTPException(429, "Today's limit for the agent is reached. Try again tomorrow.")
    demo, workspace_id, user_id = get_settings().demo, who.workspace_id, who.user.id

    def told():
        for name, value in a.work(body.task):
            if name == "report" and not demo:  # the public demo keeps nothing that visitors type
                value = value | {"id": _draft(workspace_id, user_id, value)}
            yield name, value

    return _stream(told())


def _draft(workspace_id: str, user_id: str, report: dict) -> str:
    with Session(get_engine()) as db:
        db.execute(delete(AgentReport).where(AgentReport.approved_at.is_(None),
                                             AgentReport.created_at < now() - DAY))  # fmt: skip
        r = AgentReport(
            workspace_id=workspace_id, created_by=user_id, task=report["task"], body=report
        )
        db.add(r)
        db.commit()
        return r.id


# --- reports: the server keeps what the agent wrote, a person decides whether it stays ---------
@router.get("/reports")
def reports(who: Viewer, db: DB) -> list[dict]:
    rows = db.scalars(
        select(AgentReport)
        .where(AgentReport.workspace_id == who.workspace_id, AgentReport.approved_at.is_not(None))
        .order_by(AgentReport.approved_at.desc())
        .limit(200)
    )
    return [{"id": r.id, "task": r.task, "approved_by": r.approved_by, "approved_at": r.approved_at}
            for r in rows]  # fmt: skip


def _visible(db: Session, report_id: str, who: Access) -> AgentReport:
    r = owned(db, AgentReport, report_id, who.workspace_id)
    if r.approved_at is None and r.created_by != who.user.id:
        raise HTTPException(404, "Not found in this workspace.")
    return r


@router.get("/reports/{report_id}")
def report(report_id: str, who: Viewer, db: DB) -> dict:
    r = _visible(db, report_id, who)
    return r.body | {"id": r.id, "approved_by": r.approved_by, "approved_at": r.approved_at}


@router.post("/reports/{report_id}/approve")
def approve(report_id: str, who: Researcher, request: Request, db: DB) -> dict:
    r = _visible(db, report_id, who)
    if r.approved_at is None:
        r.approved_by, r.approved_at = who.user.name, now()
        audit(db, request, who.user.email, "report.approved", r.task, who.workspace_id)
        db.commit()
    return {"id": r.id, "approved_by": r.approved_by, "approved_at": r.approved_at}


@router.delete("/reports/{report_id}", status_code=204)
def discard(report_id: str, who: Researcher, request: Request, db: DB) -> Response:
    r = _visible(db, report_id, who)
    if r.created_by != who.user.id and who.role != "owner":
        raise HTTPException(403, "Only its author or an owner can delete this report.")
    if r.approved_at:
        audit(db, request, who.user.email, "report.deleted", r.task, who.workspace_id)
    db.delete(r)
    db.commit()
    return Response(status_code=204)
