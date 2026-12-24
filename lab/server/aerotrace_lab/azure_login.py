"""Sign in to PostgreSQL on Azure without a password.

Kubernetes gives each pod a signed file that says who it is. Microsoft Entra exchanges it for a
token that is valid for about an hour, and PostgreSQL accepts that token in place of a password.
Nothing that opens the database is stored anywhere, so there is nothing to steal or to renew.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import httpx

SCOPE = "https://ossrdbms-aad.database.windows.net/.default"
_lock, _token, _until = threading.Lock(), "", 0.0


def token() -> str:
    global _token, _until
    with _lock:
        if time.time() < _until:
            return _token
        e = os.environ  # set in the pod by Azure workload identity
        r = httpx.post(
            f"{e['AZURE_AUTHORITY_HOST'].rstrip('/')}/{e['AZURE_TENANT_ID']}/oauth2/v2.0/token",
            data={
                "grant_type": "client_credentials",
                "client_id": e["AZURE_CLIENT_ID"],
                "scope": SCOPE,
                "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                # Read each time: Kubernetes replaces this file
                "client_assertion": Path(e["AZURE_FEDERATED_TOKEN_FILE"]).read_text("utf-8"),
            },
            timeout=20,
        )
        if r.status_code != 200:  # the reason, never the request, which holds the proof of identity
            why = r.json().get("error_description", "") if "json" in r.headers.get("content-type", "") else ""  # fmt: skip
            raise RuntimeError(f"Entra refused the sign-in ({r.status_code}): {why[:200]}")
        d = r.json()
        # A connection that is open stays open when its token ends. Only new ones need a fresh one
        _token, _until = d["access_token"], time.time() + int(d["expires_in"]) - 300
        return _token


def give_token(_dialect, _record, _args, params: dict) -> None:
    """SQLAlchemy calls this before each new connection."""
    params["password"] = token()
