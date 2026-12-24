"""Team, invitations, API tokens and the activity log."""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from ..db import now
from ..deps import DB, Owner, Researcher, Viewer, owned
from ..library import forget_reader
from ..models import (
    ApiToken,
    AuditEvent,
    Experiment,
    Invite,
    Membership,
    QuestionSet,
    Review,
    Run,
    RunItem,
    User,
)
from ..security import TOKEN_PREFIX, audit, digest, new_token
from ..settings import get_settings
from .auth import invite_expiry

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["workspace"])
Role = Literal["viewer", "researcher", "owner"]


@router.get("/overview")
def overview(a: Viewer, db: DB) -> dict:
    def count(q):
        return db.scalar(q) or 0

    w = a.workspace_id
    runs = select(func.count(Run.id)).join(Experiment).where(Experiment.workspace_id == w)
    recent = db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == w)
                        .order_by(AuditEvent.id.desc()).limit(8))  # fmt: skip
    return {
        "experiments": count(select(func.count(Experiment.id)).where(Experiment.workspace_id == w)),
        "runs_complete": count(runs.where(Run.status == "complete")),
        "runs_awaiting": count(runs.where(Run.status == "awaiting")),
        "question_sets": count(select(func.count(QuestionSet.id)).where(QuestionSet.workspace_id == w)),
        "reviews": count(select(func.count(Review.id)).join(RunItem).join(Run).join(Experiment)
                         .where(Experiment.workspace_id == w)),
        "activity": [_event(e, False) for e in recent],
    }  # fmt: skip


def _event(e: AuditEvent, with_address: bool) -> dict:
    out = {"id": e.id, "at": e.at, "actor": e.actor, "action": e.action, "target": e.target}
    return out | {"address": e.address} if with_address else out


@router.get("/activity")
def activity(a: Owner, db: DB, before: int | None = None) -> dict:
    q = select(AuditEvent).where(AuditEvent.workspace_id == a.workspace_id)
    if before:
        q = q.where(AuditEvent.id < before)
    rows = db.scalars(q.order_by(AuditEvent.id.desc()).limit(51)).all()
    return {"events": [_event(e, True) for e in rows[:50]], "more": len(rows) > 50}


# --- members -------------------------------------------------------------------------------


@router.get("/members")
def members(a: Viewer, db: DB) -> dict:
    rows = db.scalars(select(Membership).join(User).where(Membership.workspace_id == a.workspace_id)
                      .order_by(User.name))  # fmt: skip
    pending = []
    if a.role == "owner":
        pending = db.scalars(select(Invite).where(
            Invite.workspace_id == a.workspace_id, Invite.accepted_at.is_(None),
            Invite.expires_at > now()).order_by(Invite.expires_at)).all()  # fmt: skip
    return {
        "members": [{"id": m.id, "user_id": m.user_id, "name": m.user.name, "email": m.user.email, "role": m.role, "two_factor": m.user.totp_enabled if a.role == "owner" else None}
                    for m in rows],
        "invites": [{"id": i.id, "email": i.email, "role": i.role, "expires_at": i.expires_at} for i in pending],
    }  # fmt: skip


class InviteIn(BaseModel):
    email: EmailStr
    role: Role


@router.post("/invites", status_code=201)
def invite(body: InviteIn, a: Owner, request: Request, db: DB) -> dict:
    email = body.email.lower()
    if db.scalar(select(Membership.id).join(User).where(Membership.workspace_id == a.workspace_id,
                                                        User.email == email)):  # fmt: skip
        raise HTTPException(409, "This person is already a member.")
    for old in db.scalars(select(Invite).where(Invite.workspace_id == a.workspace_id, Invite.email == email,
                                               Invite.accepted_at.is_(None))):  # fmt: skip
        db.delete(old)
    token = new_token()
    i = Invite(workspace_id=a.workspace_id, email=email, role=body.role, token_hash=digest(token),
               created_by=a.user.id, expires_at=invite_expiry())  # fmt: skip
    db.add(i)
    audit(db, request, a.user.email, "member.invited", f"{email} as {body.role}", a.workspace_id)
    db.commit()
    # In the fragment (#), the token is never sent to a server or written to an access log.
    return {
        "id": i.id,
        "link": f"{get_settings().public_url}/invite#{token}",
        "expires_at": i.expires_at,
    }


@router.delete("/invites/{invite_id}", status_code=204)
def cancel_invite(invite_id: str, a: Owner, request: Request, db: DB) -> None:
    i = owned(db, Invite, invite_id, a.workspace_id)
    audit(db, request, a.user.email, "member.invite_cancelled", i.email, a.workspace_id)
    db.delete(i)
    db.commit()


class RoleIn(BaseModel):
    role: Role


def _keep_one_owner(db, m: Membership) -> None:
    # The rows are locked, so two owners cannot remove each other at the same moment.
    owners = db.scalars(select(Membership).where(Membership.workspace_id == m.workspace_id,
                                                 Membership.role == "owner").with_for_update()).all()  # fmt: skip
    if m.role == "owner" and len(owners) < 2:
        raise HTTPException(
            409, "A workspace needs at least one owner. Choose another owner first."
        )


@router.patch("/members/{member_id}")
def change_role(member_id: str, body: RoleIn, a: Owner, request: Request, db: DB) -> dict:
    m = owned(db, Membership, member_id, a.workspace_id)
    if body.role != "owner":
        _keep_one_owner(db, m)
    m.role = body.role
    audit(
        db,
        request,
        a.user.email,
        "member.role_changed",
        f"{m.user.email} to {body.role}",
        a.workspace_id,
    )
    db.commit()
    return {"id": m.id, "role": m.role}


@router.delete("/members/{member_id}", status_code=204)
def remove_member(member_id: str, a: Owner, request: Request, db: DB) -> None:
    m = owned(db, Membership, member_id, a.workspace_id)
    _keep_one_owner(db, m)
    forget_reader(
        db, a.workspace_id, m.user_id
    )  # an old right must not return with a new invitation
    audit(db, request, a.user.email, "member.removed", m.user.email, a.workspace_id)
    db.delete(m)
    db.commit()


# --- API tokens ----------------------------------------------------------------------------


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    days: int = Field(default=30, ge=1, le=365)


@router.get("/tokens")
def tokens(a: Researcher, db: DB) -> list[dict]:
    q = (
        select(ApiToken)
        .where(ApiToken.workspace_id == a.workspace_id)
        .order_by(ApiToken.created_at.desc())
    )
    if a.role != "owner":
        q = q.where(ApiToken.created_by == a.user.id)
    return [{"id": t.id, "name": t.name, "prefix": t.prefix, "created_by": t.creator.name,
             "expires_at": t.expires_at, "last_used_at": t.last_used_at} for t in db.scalars(q)]  # fmt: skip


@router.post("/tokens", status_code=201)
def create_token(body: TokenIn, a: Researcher, request: Request, db: DB) -> dict:
    raw = TOKEN_PREFIX + new_token()
    t = ApiToken(workspace_id=a.workspace_id, created_by=a.user.id, name=body.name.strip() or "Token", prefix=raw[:10],
                 token_hash=digest(raw), expires_at=now() + timedelta(days=body.days))  # fmt: skip
    db.add(t)
    audit(db, request, a.user.email, "token.created", t.name, a.workspace_id)
    db.commit()
    return {"id": t.id, "token": raw, "expires_at": t.expires_at}  # shown this once, never stored


@router.delete("/tokens/{token_id}", status_code=204)
def revoke_token(token_id: str, a: Researcher, request: Request, db: DB) -> None:
    t = owned(db, ApiToken, token_id, a.workspace_id)
    if a.role != "owner" and t.created_by != a.user.id:
        raise HTTPException(404, "Not found in this workspace.")
    audit(db, request, a.user.email, "token.revoked", t.name, a.workspace_id)
    db.delete(t)
    db.commit()
