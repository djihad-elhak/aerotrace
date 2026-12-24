"""Tries to leave the network, and fails if it succeeds: aerotrace-lab check-offline

Run it where the website runs. A blocked connection that nobody tried is only a promise.
"""

from __future__ import annotations

import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from aerotrace.config import Settings
from aerotrace.llm import Unavailable, from_env

SECONDS = 4
WAYS_OUT = [
    ("a web server, by address", "tcp", "1.1.1.1", 443),
    ("a second one, on port 80", "tcp", "8.8.4.4", 80),
    ("a public name server", "udp", "8.8.8.8", 53),
    ("the keys of the cloud machine", "tcp", "169.254.169.254", 80),
]
NAMES = "names on the internet"
# "example.com" as a name server expects it: some data can leave inside such questions
QUESTION = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"


def reaches(way: str, host: str, port: int, seconds: float = SECONDS) -> bool:
    kind = socket.SOCK_STREAM if way == "tcp" else socket.SOCK_DGRAM
    try:
        with socket.socket(socket.AF_INET, kind) as s:
            s.settimeout(seconds)
            s.connect((host, port))
            if way == "udp":
                s.send(QUESTION)
                s.recv(512)
        return True
    except OSError:
        return False


def resolves(name: str) -> bool:
    try:
        return bool(socket.getaddrinfo(name, 443))
    except OSError:
        return False


def model_answers() -> str | None:
    llm = from_env(Settings().model_dir)
    if llm is None:
        return None
    try:
        return llm.complete(
            [{"role": "user", "content": "Reply with the word ready. /no_think"}], None, 20
        )
    except Unavailable as e:
        print(f"({e})")
        return None


def wait_closed(patience: float = 90, calm: float = 2) -> int:
    """Kubernetes applies its network rules shortly after a pod starts: up to 0.9 s, measured. This
    runs before the program and holds it back until no way out has worked for `calm` seconds."""
    start = last_open = time.monotonic()
    with ThreadPoolExecutor(len(WAYS_OUT) or 1) as pool:
        while (now := time.monotonic()) - start < patience:
            if any(pool.map(lambda w: reaches(*w[1:], seconds=1), WAYS_OUT)):
                last_open = time.monotonic()
            elif now - last_open >= calm:
                print(f"closed, after {last_open - start:.1f} s")
                return 0
            time.sleep(0.1)
    print("A way out is still open. The program is not started.")
    return 1


def main() -> int:
    tries = [(name, reaches(*way)) for name, *way in WAYS_OUT]
    tries.append((NAMES, resolves("example.com")))
    proxies = [k for k in os.environ if k.lower() in ("http_proxy", "https_proxy", "all_proxy")]
    if proxies:
        tries.append((f"a proxy, set in {', '.join(proxies)}", True))
    for name, is_open in tries:
        print(f"{'OPEN' if is_open else 'blocked':8} {name}")
    said = model_answers()
    where = urlsplit(os.environ.get("AEROTRACE_LLM_URL", "")).netloc or "this process"
    print(f"{'works' if said else 'FAILED':8} the language model, in {where}")
    return int(any(is_open for _, is_open in tries) or not said)
