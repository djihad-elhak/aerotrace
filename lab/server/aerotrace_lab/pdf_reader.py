"""Reads one PDF in a separate process: python -m aerotrace_lab.pdf_reader < file.pdf

A PDF comes from outside and its format is complex. Here a hostile file can only crash or slow down
a process that has no keys, no database, and limited time and memory.
"""

import io
import json
import logging
import sys

MAX_CHARACTERS = 5_000_000


def read(raw: bytes, max_pages: int) -> dict:
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(raw))
    if pdf.is_encrypted:
        return {"error": "This PDF is protected by a password. Remove the password first."}
    if len(pdf.pages) > max_pages:
        return {
            "error": f"This PDF has {len(pdf.pages)} pages. The limit is {max_pages}. Split it."
        }
    pages, size = [], 0
    for p in pdf.pages:
        pages.append((p.extract_text() or "").replace("\x00", ""))
        size += len(pages[-1])
        if size > MAX_CHARACTERS:
            return {"error": "This PDF holds too much text. Split it."}
    return {"pages": pages}


def main() -> None:
    try:  # Linux and macOS. On Windows only the time limit of the parent applies
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
        resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    except (ImportError, ValueError, OSError):
        pass
    logging.disable(logging.CRITICAL)
    try:
        out = read(sys.stdin.buffer.read(), int(sys.argv[1]))
    except Exception:
        out = {"error": "This PDF is damaged or uses an unknown format."}
    sys.stdout.buffer.write(json.dumps(out).encode())


if __name__ == "__main__":
    main()
