"""Tries, from inside the website's own pod, what an intruder there would try: check-access

Prints one line for each attempt and fails if one of them works.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path

from sqlalchemy.engine import make_url

from .offline import reaches
from .rights import attempts
from .settings import get_settings


def main() -> int:
    tries = [(f"in the database: {n}", done) for n, done in attempts()]
    tries.append(("read the keys of the cloud machine", reaches("tcp", "169.254.169.254", 80)))
    api = os.environ.get("KUBERNETES_SERVICE_HOST", "")
    if api:
        port = int(os.environ.get("KUBERNETES_SERVICE_PORT", "443"))
        tries.append(("talk to the control of the cluster", reaches("tcp", api, port)))
    token = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
    tries.append(("find a cluster token", token.exists()))
    host = make_url(get_settings().database_url).host or "localhost"
    tries.append(("reach another port of the database machine", reaches("tcp", host, 22)))
    try:
        Path("/app/intruder").write_text("x")
        tries.append(("change its own program", True))
    except OSError:
        tries.append(("change its own program", False))
    for name, worked in tries:
        print(f"{'POSSIBLE' if worked else 'refused':9} {name}")
    where = socket.getaddrinfo(host, None)[0][4][0]
    print(f"database address seen from here: {where}")
    return int(any(worked for _, worked in tries))
