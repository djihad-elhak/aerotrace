from __future__ import annotations

import re
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from .. import two_factor
from ..db import now
from ..deps import DB, CurrentSession, CurrentUser
from ..models import Invite, LoginSession, Membership, User
from ..security import (
    audit,
    clear_failed_logins,
    client_address,
    digest,
    hash_password,
    login_blocked,
    new_token,
    password_problem,
    record_failed_login,
    verify_password,
)  # fmt: skip
from ..settings import get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])
DEMO_GUEST = "guest@demo.example.org"
DEMO_SESSIONS = 500
Password = Field(min_length=1, max_length=200)


Code = Field(default="", max_length=40)


class Login(BaseModel):
    email: EmailStr
    password: str = Password
    code: str = Code


class Accept(BaseModel):
    token: str = Field(min_length=20, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    password: str = Password
    code: str = Code


class PasswordChange(BaseModel):
    current: str = Password
    new: str = Password


def _start_session(db, request: Request, response: Response, user: User) -> dict:
    cfg, token = get_settings(), new_token()
    s = LoginSession(
        user_id=user.id, token_hash=digest(token), csrf_token=new_token(),
        address=client_address(request), user_agent=request.headers.get("user-agent", "")[:200],
    )  # fmt: skip
    db.add(s)
    response.set_cookie(cfg.cookie_name, token, max_age=cfg.session_max_days * 86400, path="/",
                        httponly=True, secure=cfg.production, samesite="strict")  # fmt: skip
    return _me(db, user, s.csrf_token)


def _me(db, user: User, csrf: str) -> dict:
    ms = db.scalars(select(Membership).where(Membership.user_id == user.id)).all()
    return {
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "two_factor": user.totp_enabled,
        },
        "csrf_token": csrf,
        "demo": get_settings().demo,
        "workspaces": [
            {"id": m.workspace_id, "name": m.workspace.name, "role": m.role}
            for m in sorted(ms, key=lambda m: m.created_at)
        ],
    }


@router.post("/login")
def login(body: Login, request: Request, response: Response, db: DB) -> dict:
    email, address = body.email.lower(), client_address(request)
    if login_blocked(db, email, address):
        minutes = get_settings().login_window_minutes
        raise HTTPException(429, f"Too many attempts. Wait {minutes} minutes and try again.")
    user = db.scalar(select(User).where(User.email == email))
    if (
        not verify_password(user.password_hash if user else None, body.password)
        or not user.is_active
    ):
        record_failed_login(db, email, address)
        audit(db, request, email, "auth.login_failed")
        db.commit()
        raise HTTPException(401, "Wrong email or password.")
    if user.totp_enabled:
        if not body.code:
            return {"needs_code": True}  # no session, no cookie: only the next question
        if not two_factor.check(db, user, body.code):
            record_failed_login(db, email, address)
            audit(db, request, email, "auth.code_failed")
            db.commit()
            raise HTTPException(401, "Wrong or already used code.")
    clear_failed_logins(db, email, address)
    audit(db, request, email, "auth.login")
    out = _start_session(db, request, response, user)
    db.commit()
    return out


@router.post("/demo")
def demo(request: Request, response: Response, db: DB) -> dict:
    """Open the public demo as the shared guest, who can look at everything and change nothing."""
    user = get_settings().demo and db.scalar(select(User).where(User.email == DEMO_GUEST))
    if not user:
        raise HTTPException(404, "There is no public demo here.")
    out = _start_session(db, request, response, user)
    db.flush()
    keep = select(LoginSession.id).order_by(LoginSession.created_at.desc()).limit(DEMO_SESSIONS)
    db.execute(delete(LoginSession).where(LoginSession.id.not_in(keep)))
    # The demo keeps nothing about its visitors
    db.execute(update(LoginSession).values(address="", user_agent=""))
    db.commit()
    return out


@router.get("/me")
def me(s: CurrentSession, db: DB) -> dict:
    return _me(db, s.user, s.csrf_token)


@router.post("/logout", status_code=204)
def logout(s: CurrentSession, db: DB, response: Response) -> None:
    db.delete(s)
    db.commit()
    cfg = get_settings()
    response.delete_cookie(
        cfg.cookie_name, path="/", secure=cfg.production, httponly=True, samesite="strict"
    )


@router.post("/password", status_code=204)
def change_password(body: PasswordChange, s: CurrentSession, request: Request, db: DB) -> None:
    address = client_address(request)
    if login_blocked(db, s.user.email, address):
        raise HTTPException(429, "Too many attempts. Try again later.")
    if not verify_password(s.user.password_hash, body.current):
        record_failed_login(db, s.user.email, address)
        db.commit()
        raise HTTPException(400, "The current password is wrong.")
    if problem := password_problem(body.new, s.user.email):
        raise HTTPException(422, problem)
    s.user.password_hash = hash_password(body.new)
    # Whoever knew the old password is signed out everywhere else.
    db.execute(
        delete(LoginSession).where(LoginSession.user_id == s.user_id, LoginSession.id != s.id)
    )
    audit(db, request, s.user.email, "auth.password_changed")
    db.commit()


class Confirmation(BaseModel):
    password: str = Password
    code: str = Code


def _confirm_password(db, s: LoginSession, password: str, address: str) -> None:
    """A stolen open session must not be enough to change how the account is protected."""
    if login_blocked(db, s.user.email, address):
        raise HTTPException(429, "Too many attempts. Try again later.")
    if not verify_password(s.user.password_hash, password):
        record_failed_login(db, s.user.email, address)
        db.commit()
        raise HTTPException(400, "The password is wrong.")


@router.post("/two-factor/setup")
def two_factor_setup(body: Confirmation, s: CurrentSession, request: Request, db: DB) -> dict:
    _confirm_password(db, s, body.password, client_address(request))
    if s.user.totp_enabled:
        raise HTTPException(409, "Two-factor login is already on.")
    secret = two_factor.new_secret()
    s.user.totp_secret = two_factor.encrypt(secret)
    db.commit()
    return {"secret": secret, "qr": two_factor.qr(secret, s.user.email)}


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=40)


@router.post("/two-factor/enable")
def two_factor_enable(body: CodeIn, s: CurrentSession, request: Request, db: DB) -> dict:
    address = client_address(request)
    if login_blocked(db, s.user.email, address):
        raise HTTPException(429, "Too many attempts. Try again later.")
    if s.user.totp_enabled or not s.user.totp_secret:
        raise HTTPException(409, "Start the setup again.")
    if not two_factor.check(db, s.user, body.code):
        record_failed_login(db, s.user.email, address)
        db.commit()
        raise HTTPException(400, "This code does not match. Check the clock of your phone.")
    codes = two_factor.new_recovery_codes()
    s.user.totp_enabled, s.user.recovery_codes = True, [digest(c) for c in codes]
    db.execute(
        delete(LoginSession).where(LoginSession.user_id == s.user_id, LoginSession.id != s.id)
    )
    audit(db, request, s.user.email, "auth.two_factor_on")
    db.commit()
    return {"recovery_codes": codes}


@router.post("/two-factor/disable", status_code=204)
def two_factor_disable(body: Confirmation, s: CurrentSession, request: Request, db: DB) -> None:
    address = client_address(request)
    _confirm_password(db, s, body.password, address)
    if not s.user.totp_enabled or not two_factor.check(db, s.user, body.code):
        record_failed_login(db, s.user.email, address)
        db.commit()
        raise HTTPException(400, "Wrong or already used code.")
    s.user.totp_secret, s.user.totp_enabled, s.user.recovery_codes = None, False, []
    audit(db, request, s.user.email, "auth.two_factor_off")
    db.commit()


@router.get("/sessions")
def sessions(s: CurrentSession, db: DB) -> list[dict]:
    rows = db.scalars(select(LoginSession).where(LoginSession.user_id == s.user_id)
                      .order_by(LoginSession.last_seen_at.desc()))  # fmt: skip
    return [{"id": r.id, "current": r.id == s.id, "address": r.address, "last_seen_at": r.last_seen_at,
             "device": _device(r.user_agent)} for r in rows]  # fmt: skip


def _device(ua: str) -> str:
    browser = next((n for n, k in (("Edge", "Edg/"), ("Firefox", "Firefox/"), ("Chrome", "Chrome/"),
                                   ("Safari", "Safari/")) if k in ua), "Unknown browser")  # fmt: skip
    system = next((n for n, k in (("Windows", "Windows"), ("Android", "Android"), ("iOS", "iPhone"),
                                  ("macOS", "Mac OS"), ("Linux", "Linux")) if k in ua), "")  # fmt: skip
    return f"{browser} on {system}" if system else browser


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: str, user: CurrentUser, db: DB) -> None:
    r = db.get(LoginSession, session_id)
    if r is None or r.user_id != user.id:
        raise HTTPException(404, "Session not found.")
    db.delete(r)
    db.commit()


def _valid_invite(db, token: str) -> Invite:
    i = db.scalar(select(Invite).where(Invite.token_hash == digest(token)))
    if i is None or i.accepted_at or i.expires_at < now():
        raise HTTPException(
            404, "This invitation has expired or was already used. Ask for a new one."
        )
    return i


class InviteToken(BaseModel):
    token: str = Field(min_length=20, max_length=100)


@router.post("/invite")
def read_invite(body: InviteToken, db: DB) -> dict:
    i = _valid_invite(db, body.token)
    user = db.scalar(select(User).where(User.email == i.email))
    return {
        "email": i.email,
        "workspace": i.workspace.name,
        "role": i.role,
        "has_account": user is not None,
        "needs_code": bool(user and user.totp_enabled),
    }


@router.post("/accept")
def accept_invite(body: Accept, request: Request, response: Response, db: DB) -> dict:
    i, address = _valid_invite(db, body.token), client_address(request)
    user = db.scalar(select(User).where(User.email == i.email))
    if user:  # an invitation never replaces the password of an existing account
        if login_blocked(db, i.email, address):
            raise HTTPException(429, "Too many attempts. Try again later.")
        if not verify_password(user.password_hash, body.password) or not user.is_active:
            record_failed_login(db, i.email, address)
            db.commit()
            raise HTTPException(401, "You already have an account. Enter its password.")
        if user.totp_enabled and not two_factor.check(db, user, body.code):
            record_failed_login(db, i.email, address)
            db.commit()
            raise HTTPException(401, "Enter a valid code from your authenticator app.")
    else:
        if problem := password_problem(body.password, i.email):
            raise HTTPException(422, problem)
        name = re.sub(r"\s+", " ", body.name).strip()
        if not name:
            raise HTTPException(422, "Enter your name.")
        user = User(email=i.email, name=name, password_hash=hash_password(body.password))
        db.add(user)
        db.flush()
    i.accepted_at = now()
    if not db.scalar(select(Membership.id).where(Membership.workspace_id == i.workspace_id,
                                                 Membership.user_id == user.id)):  # fmt: skip
        db.add(Membership(workspace_id=i.workspace_id, user_id=user.id, role=i.role))
    audit(db, request, i.email, "member.joined", i.role, i.workspace_id)
    try:
        db.flush()
        out = _start_session(db, request, response, user)
        db.commit()
    except IntegrityError as e:
        raise HTTPException(409, "This invitation was just used.") from e
    return out


def invite_expiry():
    return now() + timedelta(days=get_settings().invite_days)
