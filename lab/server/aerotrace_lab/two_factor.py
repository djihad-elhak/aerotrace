"""Time-based one-time codes (RFC 6238), as used by every authenticator app."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

import segno
from cryptography.fernet import Fernet
from sqlalchemy import update
from sqlalchemy.orm import Session

from .models import User
from .security import digest
from .settings import get_settings

STEP = 30


def _box() -> Fernet:
    key = hashlib.sha256(b"aerotrace-lab two-factor" + get_settings().secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(secret: str) -> str:
    return _box().encrypt(secret.encode()).decode()


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def new_recovery_codes(n: int = 8) -> list[str]:
    raw = [base64.b32encode(secrets.token_bytes(10)).decode().lower() for _ in range(n)]
    return ["-".join(r[i : i + 4] for i in range(0, 16, 4)) for r in raw]


def code_at(secret: str, step: int) -> str:
    mac = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def qr(secret: str, email: str) -> str:
    label = quote(f"AeroTrace Lab:{email}")
    uri = f"otpauth://totp/{label}?secret={secret}&issuer=AeroTrace%20Lab"
    return segno.make(uri, error="m").svg_data_uri(scale=5, border=3, light="#fff")


def check(db: Session, user: User, code: str) -> bool:
    """Accept the current code or one 30 s step either side, once each; or a recovery code.

    The step is claimed with a conditional UPDATE, so the same code sent twice at the same
    moment is accepted only once.
    """
    code = code.strip().lower().replace(" ", "")
    if code.isdigit() and len(code) == 6 and user.totp_secret:
        secret, t = _box().decrypt(user.totp_secret.encode()).decode(), int(time.time()) // STEP
        for step in (t - 1, t, t + 1):
            if hmac.compare_digest(code_at(secret, step), code):
                claimed = db.execute(
                    update(User)
                    .where(User.id == user.id, User.totp_last_step < step)
                    .values(totp_last_step=step)
                )
                return claimed.rowcount == 1
        return False
    db.refresh(user, with_for_update=True)
    if user.totp_enabled and (d := digest(code)) in user.recovery_codes:
        user.recovery_codes = [c for c in user.recovery_codes if c != d]
        return True
    return False
