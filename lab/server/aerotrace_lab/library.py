"""Private documents: reading a PDF, who may see what, and an index per set of rights.

Access is decided in one place, `readable`, inside the database query. Every function that returns
text goes through it, so a forbidden passage never enters the memory of a request.
"""

from __future__ import annotations

import ipaddress
import json
import os
import subprocess
import sys
import threading
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from aerotrace.library import PrivateChunk, PrivateIndex, chunk, split_pages
from aerotrace.llm import Fallback
from sqlalchemy import Select, delete, or_, select
from sqlalchemy.orm import Session

from .deps import Access
from .models import Document, DocumentPassage, DocumentReader
from .settings import get_settings

READ_SECONDS = 90
KEPT_INDEXES = 16


class Unreadable(ValueError):
    pass


# --- who may see what --------------------------------------------------------------------------
def readable(q: Select, who: Access) -> Select:
    """Keep only documents of this workspace that are open to everyone or shared with this person.

    The role does not matter: the owner of a workspace has no right to read a private document.
    """
    shared = select(DocumentReader.document_id).where(DocumentReader.user_id == who.user.id)
    return q.where(Document.workspace_id == who.workspace_id,
                   or_(Document.everyone, Document.id.in_(shared)))  # fmt: skip


def forget_reader(db: Session, workspace_id: str, user_id: str) -> None:
    here = select(Document.id).where(Document.workspace_id == workspace_id)
    db.execute(delete(DocumentReader).where(DocumentReader.user_id == user_id,
                                            DocumentReader.document_id.in_(here)))  # fmt: skip


# --- reading a file ----------------------------------------------------------------------------
def read_pdf(raw: bytes) -> list[str]:
    if not raw[:1024].lstrip().startswith(b"%PDF-"):
        raise Unreadable("This is not a PDF file.")
    # Not the environment of the server: it holds the database address and the model key
    env = {k: v for k in ("SYSTEMROOT", "PATH", "TEMP") if (v := os.environ.get(k))}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    try:
        p = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "aerotrace_lab.pdf_reader", str(get_settings().max_pages)],
            input=raw, capture_output=True, timeout=READ_SECONDS, env=env)  # fmt: skip
        out = json.loads(p.stdout)
    except subprocess.TimeoutExpired:
        raise Unreadable("This PDF takes too long to read. Split it.") from None
    except ValueError:  # the process was stopped by a limit
        raise Unreadable("This PDF is damaged or too heavy to read.") from None
    if "error" in out:
        raise Unreadable(out["error"])
    if sum(len(x.split()) for x in out["pages"]) < 20:
        raise Unreadable("No text was found. Scanned pages must go through text recognition first.")
    return out["pages"]


def passages(encoder, name: str, pages: list[str]) -> list[DocumentPassage]:
    parts = split_pages(pages)
    # Encoded with its document and heading: "8 pounds" alone means nothing
    vectors = encoder.encode([f"{name}. {h}. {t}" if h else f"{name}. {t}" for _, h, t in parts])
    return [
        DocumentPassage(position=i, page=page, heading=h[:100], text=t,
                        vector=v.astype("<f4").tobytes())
        for i, ((page, h, t), v) in enumerate(zip(parts, vectors, strict=True))
    ]  # fmt: skip


def passages_for(db: Session, who: Access) -> tuple[list[PrivateChunk], list[np.ndarray]]:
    """Everything this person may read, in reading order."""
    q = readable(select(Document.id, Document.name, DocumentPassage)
                 .join(DocumentPassage, DocumentPassage.document_id == Document.id), who)  # fmt: skip
    chunks, vectors = [], []
    order = (Document.created_at, Document.id, DocumentPassage.position)
    for doc, name, p in db.execute(q.order_by(*order)):
        chunks.append(chunk(doc, name, p.position, p.page, p.heading, p.text))
        vectors.append(np.frombuffer(p.vector, "<f4"))
    return chunks, vectors


# --- searching ---------------------------------------------------------------------------------
class Indexes:
    """Indexes in memory, one per set of documents. The set comes from the database at each question,
    so a right that was withdrawn a second ago leads to another set, and never to the old index."""

    def __init__(self):
        self.kept: OrderedDict[frozenset, PrivateIndex] = OrderedDict()
        self.lock = threading.Lock()

    def for_reader(self, db: Session, who: Access) -> PrivateIndex | None:
        key = frozenset(db.scalars(readable(select(Document.id), who)))
        if not key:
            return None
        with self.lock:
            if key in self.kept:
                self.kept.move_to_end(key)
                return self.kept[key]
        chunks, vectors = passages_for(db, who)
        if not chunks:
            return None
        index = PrivateIndex(chunks, np.stack(vectors))
        with self.lock:
            # Stored under what was really read, in case the rights changed between the two queries
            self.kept[frozenset(c.document for c in chunks)] = index
            while len(self.kept) > KEPT_INDEXES:
                self.kept.popitem(last=False)
        return index

    def forget(self, document_id: str) -> None:
        with self.lock:
            for key in [k for k in self.kept if document_id in k]:
                del self.kept[key]


indexes = Indexes()


# --- where private text may go -----------------------------------------------------------------
def _inside(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    if not url or host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return True  # no address: the model runs inside this process
    try:
        address = ipaddress.ip_address(host)
        return address.is_private or address.is_loopback
    except ValueError:
        return "." not in host  # a service name inside the cluster


def models_outside(llm) -> list[str]:
    models = llm.models if isinstance(llm, Fallback) else [llm] if llm else []
    return [m.name for m in models if not _inside(getattr(m, "url", ""))]


def may_send(llm) -> bool:
    """Private text goes to a model outside the network only if the administrator allows it."""
    cfg = get_settings()
    if cfg.private_to_outside_model or cfg.demo:  # the demo holds invented texts only
        return True
    return not models_outside(llm)
