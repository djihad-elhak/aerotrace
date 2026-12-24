"""Passwords, tokens, login throttling. No home-made cryptography."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .db import now
from .models import AuditEvent, LoginAttempt
from .settings import get_settings

_hasher = PasswordHasher()  # Argon2id
# Verified when the account does not exist, so response time does not reveal which emails do.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))
TOKEN_PREFIX = "atl_"  # noqa: S105
MIN_PASSWORD = 12
_COMMON = ("password", "123456", "qwerty", "azerty", "motdepasse", "aerotrace", "letmein")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored or _DUMMY_HASH, password) and stored is not None
    except (Argon2Error, InvalidHashError):
        return False


def password_problem(password: str, email: str) -> str | None:
    low = password.lower()
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(set(low)) < 5 or any(c in low for c in _COMMON):
        return "This password is too easy to guess."
    if email.split("@")[0].lower() in low:
        return "Do not use your email address in the password."
    return None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def digest(token: str) -> str:
    """Tokens carry 256 random bits, so one SHA-256 is enough. Only the digest is stored."""
    return hashlib.sha256(token.encode()).hexdigest()


def client_address(request: Request) -> str:
    if get_settings().trust_proxy and (fwd := request.headers.get("x-forwarded-for")):
        return fwd.split(",")[-1].strip()[:64]  # the last hop is the one our proxy added
    return request.client.host[:64] if request.client else ""


def login_blocked(db: Session, email: str, address: str) -> bool:
    cfg = get_settings()
    since = now() - timedelta(minutes=cfg.login_window_minutes)

    def count(key: str) -> int:
        q = select(func.count()).where(LoginAttempt.key == key, LoginAttempt.at >= since)
        return db.scalar(q) or 0

    # Account + address, so that a stranger cannot lock someone else out of their account.
    return (
        count(_account_key(email, address)) >= cfg.login_max_per_account
        or count(f"ip:{address}") >= cfg.login_max_per_address
    )


def _account_key(email: str, address: str) -> str:
    return "acc:" + digest(f"{email}|{address}")


def record_failed_login(db: Session, email: str, address: str) -> None:
    db.execute(delete(LoginAttempt).where(LoginAttempt.at < now() - timedelta(days=1)))
    db.add_all([LoginAttempt(key=_account_key(email, address)), LoginAttempt(key=f"ip:{address}")])


def clear_failed_logins(db: Session, email: str, address: str) -> None:
    db.execute(delete(LoginAttempt).where(LoginAttempt.key == _account_key(email, address)))


def audit(db: Session, request: Request, actor: str, action: str, target: str = "",
          workspace_id: str | None = None) -> None:  # fmt: skip
    db.add(AuditEvent(actor=actor, action=action, target=target[:200], workspace_id=workspace_id,
                      address=client_address(request)))  # fmt: skip
