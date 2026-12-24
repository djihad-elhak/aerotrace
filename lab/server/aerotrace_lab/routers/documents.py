"""Private documents. Someone without the right to read gets "not found", also an owner."""

from __future__ import annotations

import re
import threading
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..assistant import assistant
from ..deps import DB, Access, Owner, Researcher, Viewer, owned
from ..library import Unreadable, indexes, passages, read_pdf, readable
from ..models import Document, DocumentPassage, DocumentReader, Membership, User
from ..security import audit
from ..settings import get_settings
from .experiments import _read_limited

router = APIRouter(prefix="/api/workspaces/{workspace_id}/documents", tags=["documents"])
one_at_a_time = threading.Lock()  # reading a file is heavy, and questions must stay fast


def _find(db: Session, document_id: str, who: Access) -> Document:
    d = db.scalar(readable(select(Document).where(Document.id == document_id), who))
    if d is None:
        raise HTTPException(404, "Not found in this workspace.")
    return d


def _out(d: Document, who: Access) -> dict:
    return {
        "id": d.id, "name": d.name, "pages": d.pages, "empty_pages": d.empty_pages,
        "created_at": d.created_at, "created_by": d.creator.name if d.creator else "A former member",
        "mine": d.created_by == who.user.id, "everyone": d.everyone,
    }  # fmt: skip


def _label(d: Document) -> str:
    """The activity log is read by owners, who may not know the name of a private document."""
    return d.name if d.everyone else f"private document {d.id[:8]}"


@router.get("")
def documents(who: Viewer, db: DB) -> dict:
    rows = db.scalars(readable(select(Document), who).order_by(Document.created_at.desc())).all()
    return {"documents": [_out(d, who) for d in rows], "max_mb": get_settings().max_upload_mb,
            "max_pages": get_settings().max_pages}  # fmt: skip


@router.get("/hidden")
def hidden(who: Owner, db: DB) -> list[dict]:
    """What an owner cannot read: enough to manage space and to delete, without the name."""
    mine = readable(select(Document.id), who)
    rows = db.scalars(select(Document).where(Document.workspace_id == who.workspace_id,
                                             Document.id.not_in(mine))
                      .order_by(Document.created_at.desc()))  # fmt: skip
    return [{"id": d.id, "label": f"Private document {d.id[:8]}", "pages": d.pages,
             "created_by": d.creator.name if d.creator else "A former member",
             "created_at": d.created_at} for d in rows]  # fmt: skip


@router.post("", status_code=201)
async def upload(who: Researcher, request: Request, db: DB,
                 x_document_name: Annotated[str, Header()]) -> dict:  # fmt: skip
    """The body is the PDF. A new document is private: sharing it is a second, deliberate step."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", unquote(x_document_name))  # a header, so not in any log
    name = re.sub(r"\.pdf$", "", " ".join(name.split()), flags=re.I)[:150].strip()
    if not name:
        raise HTTPException(422, "Give the document a name.")
    raw = await _read_limited(request)
    return await run_in_threadpool(_store, db, request, who, name, raw)


def _store(db: Session, request: Request, who: Access, name: str, raw: bytes) -> dict:
    a = assistant()
    if a is None:
        raise HTTPException(503, "The search models are not installed on this server.")
    count = select(func.count(Document.id)).where(Document.workspace_id == who.workspace_id)
    if db.scalar(count) >= get_settings().max_documents:
        raise HTTPException(409, "This workspace has reached its number of documents. Delete some.")
    db.rollback()  # nothing stays open in the database during the slow part
    if not one_at_a_time.acquire(timeout=60):
        raise HTTPException(503, "Other files are being read. Try again in a minute.")
    try:
        pages = read_pdf(raw)
        found = passages(a.with_model.retriever.encoder, name, pages)
    except Unreadable as e:
        raise HTTPException(422, str(e)) from None
    finally:
        one_at_a_time.release()
    d = Document(workspace_id=who.workspace_id, created_by=who.user.id, name=name, pages=len(pages),
                 empty_pages=[n for n, t in enumerate(pages, 1) if not t.strip()])  # fmt: skip
    db.add(d)
    db.flush()
    for p in found:
        p.document_id = d.id
    db.add_all([*found, DocumentReader(document_id=d.id, user_id=who.user.id)])
    audit(db, request, who.user.email, "document.added", _label(d), who.workspace_id)
    db.commit()
    return _out(d, who)


@router.get("/{document_id}")
def document(document_id: str, who: Viewer, db: DB) -> dict:
    d = _find(db, document_id, who)
    text = db.scalars(select(DocumentPassage).where(DocumentPassage.document_id == d.id)
                      .order_by(DocumentPassage.position))  # fmt: skip
    out = _out(d, who) | {
        "passages": [{"page": p.page, "heading": p.heading, "text": p.text} for p in text]
    }
    if d.created_by == who.user.id:
        out["readers"] = list(db.scalars(select(DocumentReader.user_id)
                                         .where(DocumentReader.document_id == d.id)))  # fmt: skip
    return out


class AccessIn(BaseModel):
    everyone: bool
    readers: list[str] = Field(default=[], max_length=500)


@router.put("/{document_id}/access")
def share(document_id: str, body: AccessIn, who: Viewer, request: Request, db: DB) -> dict:
    d = _find(db, document_id, who)
    if d.created_by != who.user.id:
        raise HTTPException(403, "Only the person who added this document can change who reads it.")
    chosen = set(body.readers) | {who.user.id}
    members = select(Membership.user_id).join(User).where(
        Membership.workspace_id == who.workspace_id, User.is_active)  # fmt: skip
    if chosen - set(db.scalars(members)):
        raise HTTPException(422, "Only members of this workspace can be added.")
    db.execute(delete(DocumentReader).where(DocumentReader.document_id == d.id))
    db.add_all(DocumentReader(document_id=d.id, user_id=u) for u in sorted(chosen))
    d.everyone = body.everyone
    to = "the whole workspace" if body.everyone else f"{len(chosen)} people"
    audit(
        db, request, who.user.email, "document.shared", f"{_label(d)} with {to}", who.workspace_id
    )
    db.commit()
    return _out(d, who) | {"readers": sorted(chosen)}


@router.delete("/{document_id}", status_code=204)
def remove(document_id: str, who: Viewer, request: Request, db: DB) -> None:
    if who.role == "owner":  # may delete without reading
        d = owned(db, Document, document_id, who.workspace_id)
    else:
        d = _find(db, document_id, who)
        if d.created_by != who.user.id:
            raise HTTPException(403, "Only its author or an owner can delete this document.")
    audit(db, request, who.user.email, "document.deleted", _label(d), who.workspace_id)
    db.delete(d)
    db.commit()
    indexes.forget(document_id)
