from __future__ import annotations

import json
import re

from aerotrace.verify import normalize
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..deps import DB, Researcher, Viewer, owned
from ..importer import ImportProblem, check_pattern, score
from ..models import Question, QuestionSet
from ..regulations import regulations
from ..security import audit

router = APIRouter(prefix="/api/workspaces/{workspace_id}/question-sets", tags=["questions"])


class QuestionIn(BaseModel):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    text: str = Field(min_length=3, max_length=1000)
    citation: str | None = Field(default=None, max_length=64)
    facts: list[str] = Field(default=[], max_length=10)
    split: str = Field(default="test", max_length=20, pattern=r"^[A-Za-z0-9_-]+$")

    @field_validator("facts")
    @classmethod
    def _facts(cls, v: list[str]) -> list[str]:
        if any(not 1 <= len(f) <= 200 for f in v):
            raise ValueError("each key fact needs 1 to 200 characters")
        return v


class SetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    # The text of a .jsonl file, one question per line, as in eval/questions.jsonl
    jsonl: str = Field(default="", max_length=5_000_000)


def problems(q: QuestionIn) -> list[str]:
    """The checks that keep a benchmark honest."""
    out = []
    try:
        for f in q.facts:
            check_pattern(f)
        if q.citation:
            m = re.match(r"^§?\s*(\d+\.\d+[a-z]?)", q.citation)
            section = m and regulations().sections.get(m[1])
            if not section:
                out.append(f"{q.citation} is not in the indexed regulations")
            elif not q.facts:
                out.append("an answerable question needs at least one key fact")
            else:
                out += [f"key fact “{f}” is not in § {section.id}" for f in q.facts
                        if not score(section.text, [f])]  # fmt: skip
            out += [f"key fact “{f}” is already given in the question" for f in q.facts
                    if score(normalize(q.text), [f])]  # fmt: skip
        elif q.facts:
            out.append("a question without a citation cannot have key facts")
    except ImportProblem as e:
        out.append(str(e))
    return out


def _parse(text: str) -> list[QuestionIn]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            d = json.loads(line)
            out.append(QuestionIn(key=d.get("key") or d["id"], text=d.get("text") or d["question"],
                                  citation=d.get("citation") or d.get("gold"), facts=d.get("facts") or [],
                                  split=d.get("split") or "test"))  # fmt: skip
        except ValidationError as e:
            raise HTTPException(
                422, f"Line {n}: {e.errors()[0]['loc'][0]}: {e.errors()[0]['msg']}"
            ) from e
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
            raise HTTPException(422, f"Line {n} is not a valid question.") from e
        if issues := problems(out[-1]):
            raise HTTPException(422, f"Line {n} ({out[-1].key}): {issues[0]}.")
    if len({q.key for q in out}) != len(out):
        raise HTTPException(422, "Two questions have the same identifier.")
    return out


def _question(q: Question) -> dict:
    return {
        "id": q.id,
        "key": q.key,
        "text": q.text,
        "citation": q.citation,
        "facts": q.facts,
        "split": q.split,
    }


def _set(s: QuestionSet, counts: dict) -> dict:
    return {"id": s.id, "name": s.name, "description": s.description, "created_at": s.created_at,
            "locked": s.locked_at is not None, "splits": counts}  # fmt: skip


def _counts(db, ids: list[str]) -> dict[str, dict]:
    rows = db.execute(select(Question.question_set_id, Question.split, Question.citation.is_(None), func.count())
                      .where(Question.question_set_id.in_(ids))
                      .group_by(Question.question_set_id, Question.split, Question.citation.is_(None)))  # fmt: skip
    out: dict[str, dict] = {}
    for sid, split, unanswerable, n in rows:
        c = out.setdefault(sid, {}).setdefault(split, {"answerable": 0, "unanswerable": 0})
        c["unanswerable" if unanswerable else "answerable"] = n
    return out


@router.get("")
def list_sets(a: Viewer, db: DB) -> list[dict]:
    rows = db.scalars(select(QuestionSet).where(QuestionSet.workspace_id == a.workspace_id)
                      .order_by(QuestionSet.created_at.desc())).all()  # fmt: skip
    counts = _counts(db, [r.id for r in rows])
    return [_set(r, counts.get(r.id, {})) for r in rows]


@router.post("", status_code=201)
def create_set(body: SetIn, a: Researcher, request: Request, db: DB) -> dict:
    s = QuestionSet(workspace_id=a.workspace_id, name=body.name.strip(), description=body.description.strip(),
                    created_by=a.user.id)  # fmt: skip
    questions = _parse(body.jsonl)
    db.add(s)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(409, "A question set already has this name.") from e
    db.add_all([Question(question_set_id=s.id, **q.model_dump()) for q in questions])
    audit(
        db,
        request,
        a.user.email,
        "questions.created",
        f"{s.name} ({len(questions)} questions)",
        a.workspace_id,
    )
    db.commit()
    return {"id": s.id, "questions": len(questions)}


@router.get("/{set_id}")
def read_set(set_id: str, a: Viewer, db: DB) -> dict:
    s = owned(db, QuestionSet, set_id, a.workspace_id)
    rows = db.scalars(
        select(Question).where(Question.question_set_id == s.id).order_by(Question.key)
    )
    return _set(s, _counts(db, [s.id]).get(s.id, {})) | {"questions": [_question(q) for q in rows]}


def _editable(db, set_id: str, workspace_id: str) -> QuestionSet:
    owned(db, QuestionSet, set_id, workspace_id)
    # Lock the row so that a question cannot change while an experiment is being created on it.
    s = db.scalar(select(QuestionSet).where(QuestionSet.id == set_id).with_for_update())
    if s.locked_at:
        raise HTTPException(
            409,
            "An experiment uses this set, so its questions can no longer change. Create a new set.",
        )
    return s


@router.post("/{set_id}/questions", status_code=201)
def add_question(set_id: str, body: QuestionIn, a: Researcher, db: DB) -> dict:
    s = _editable(db, set_id, a.workspace_id)
    if issues := problems(body):
        raise HTTPException(422, _sentence(issues))
    q = Question(question_set_id=s.id, **body.model_dump())
    db.add(q)
    return _save(db, q)


@router.put("/{set_id}/questions/{question_id}")
def edit_question(set_id: str, question_id: str, body: QuestionIn, a: Researcher, db: DB) -> dict:
    s = _editable(db, set_id, a.workspace_id)
    q = db.get(Question, question_id)
    if q is None or q.question_set_id != s.id:
        raise HTTPException(404, "Question not found.")
    if issues := problems(body):
        raise HTTPException(422, _sentence(issues))
    for k, v in body.model_dump().items():
        setattr(q, k, v)
    return _save(db, q)


@router.delete("/{set_id}/questions/{question_id}", status_code=204)
def delete_question(set_id: str, question_id: str, a: Researcher, db: DB) -> None:
    s = _editable(db, set_id, a.workspace_id)
    q = db.get(Question, question_id)
    if q is None or q.question_set_id != s.id:
        raise HTTPException(404, "Question not found.")
    db.delete(q)
    db.commit()


def _sentence(issues: list[str]) -> str:
    s = "; ".join(issues)
    return s[0].upper() + s[1:] + "."


def _save(db, q: Question) -> dict:
    try:
        db.commit()
    except IntegrityError as e:
        raise HTTPException(409, "Another question already has this identifier.") from e
    return _question(q)
