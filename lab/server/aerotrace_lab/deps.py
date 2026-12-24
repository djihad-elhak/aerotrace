"""Who is calling, and what may they do. Every route goes through one of these."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .db import get_db, now
from .models import ROLES, ApiToken, LoginSession, Membership, User
from .security import digest
from .settings import get_settings

DB = Annotated[Session, Depends(get_db)]
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def current_session(request: Request, db: DB) -> LoginSession:
    cfg = get_settings()
    token = request.cookies.get(cfg.cookie_name)
    s = token and db.scalar(
        select(LoginSession)
        .where(LoginSession.token_hash == digest(token))
        .options(joinedload(LoginSession.user))
    )
    if not s or not s.user.is_active:
        raise HTTPException(401, "Sign in to continue.")
    t = now()
    if (t - s.last_seen_at > timedelta(hours=cfg.session_idle_hours)
            or t - s.created_at > timedelta(days=cfg.session_max_days)):  # fmt: skip
        db.delete(s)
        db.commit()
        raise HTTPException(401, "Your session has expired. Sign in again.")
    if request.method not in SAFE_METHODS and not secrets.compare_digest(
        request.headers.get("x-csrf-token", "").encode(), s.csrf_token.encode()
    ):
        raise HTTPException(403, "Security check failed. Reload the page and try again.")
    if t - s.last_seen_at > timedelta(minutes=5):
        s.last_seen_at = t
        db.commit()
    return s


CurrentSession = Annotated[LoginSession, Depends(current_session)]


def current_user(s: CurrentSession) -> User:
    return s.user


CurrentUser = Annotated[User, Depends(current_user)]


@dataclass(frozen=True)
class Access:
    user: User
    workspace_id: str
    role: str


def access(minimum: str):
    """Require a role in the workspace named in the URL.

    Outsiders get 404, not 403, so they cannot find out which workspaces exist.
    """

    def check(workspace_id: str, user: CurrentUser, db: DB) -> Access:
        m = db.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id, Membership.user_id == user.id
            )
        )
        if m is None:
            raise HTTPException(404, "Workspace not found.")
        if ROLES.index(m.role) < ROLES.index(minimum):
            raise HTTPException(403, f"This action needs the {minimum} role.")
        return Access(user, workspace_id, m.role)

    return check


Viewer = Annotated[Access, Depends(access("viewer"))]
Researcher = Annotated[Access, Depends(access("researcher"))]
Owner = Annotated[Access, Depends(access("owner"))]


def token_access(db: DB, authorization: Annotated[str, Header()] = "") -> Access:
    """API tokens: valid only while the person who made them may still add results."""
    scheme, _, raw = authorization.partition(" ")
    t = scheme.lower() == "bearer" and db.scalar(
        select(ApiToken).where(ApiToken.token_hash == digest(raw.strip()))
    )
    if not t or t.expires_at < now() or not t.creator.is_active:
        raise HTTPException(401, "Invalid or expired API token.")
    m = db.scalar(
        select(Membership).where(
            Membership.workspace_id == t.workspace_id, Membership.user_id == t.created_by
        )
    )
    if m is None or m.role == "viewer":
        raise HTTPException(401, "Invalid or expired API token.")
    t.last_used_at = now()
    return Access(t.creator, t.workspace_id, m.role)


TokenAccess = Annotated[Access, Depends(token_access)]


def owned(db: Session, model, object_id: str, workspace_id: str):
    """Load an object only if it belongs to the workspace that was already authorised."""
    obj = db.get(model, object_id)
    if obj is None or obj.workspace_id != workspace_id:
        raise HTTPException(404, "Not found in this workspace.")
    return obj
