"""The live AeroTrace system inside the website: answers, comparisons and the agent.

Each method is a generator of (event, data) pairs, so the browser shows a step when it happens.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import OrderedDict
from collections.abc import Iterator
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from aerotrace.agent import MAX_STEPS, Agent, markdown
from aerotrace.config import Settings
from aerotrace.impact import load_test_sheets
from aerotrace.library import PrivateIndex
from aerotrace.llm import LLM, Fallback, from_env
from aerotrace.pipeline import Pipeline

from .library import models_outside
from .metrics import ASSISTANT, CLAIMS
from .regulations import regulations
from .settings import get_settings

log = logging.getLogger("aerotrace_lab")
Events = Iterator[tuple[str, Any]]
AGENT_CALLS = MAX_STEPS + 3  # one per decision, and at most two to write the report
REMEMBERED = 200
QUEUE = 10  # people who may wait. Each one holds a server thread, so there must be few


class Busy(RuntimeError):
    pass


class Assistant:
    def __init__(self, llm: LLM | None = None):
        cfg = Settings()
        self.llm = llm
        self.with_model, self.search_only = Pipeline(cfg), Pipeline(cfg)
        self.with_model.llm = llm
        self.search_only.retriever = self.with_model.retriever
        sheets = cfg.corpus_dir.parent / "demo" / "test_sheets.csv"
        self.agent = Agent(self.with_model, regulations().impact,
                           load_test_sheets(sheets) if sheets.exists() else [])  # fmt: skip
        self.slots = threading.BoundedSemaphore(get_settings().ai_at_once)
        self.queue = threading.BoundedSemaphore(QUEUE)
        self.memory: OrderedDict[tuple, list] = OrderedDict()  # answers to repeated questions
        self.memory_lock = threading.Lock()

    def info(self) -> dict:
        models = self.llm.models if isinstance(self.llm, Fallback) else [self.llm]
        return {
            "model": self.llm.name if self.llm else None,
            # Where questions are sent, so that people can decide what to type
            "sent_to": sorted(
                {h for m in models if (h := urlsplit(getattr(m, "url", "")).hostname)}
            ),
        }

    def recall(self, question: str, compare: bool) -> list | None:
        with self.memory_lock:
            return self.memory.get((question.lower(), compare))

    def _slot(self):
        if self.slots.acquire(blocking=False):
            return
        if not self.queue.acquire(blocking=False):
            raise Busy
        try:
            if not self.slots.acquire(timeout=30):
                raise Busy
        finally:
            self.queue.release()

    def ask(self, question: str, history: list[dict], compare: bool, use_model: bool,
            rules: bool = True, private: PrivateIndex | None = None) -> Events:  # fmt: skip
        self._slot()
        try:
            p, told = (self.with_model if use_model else self.search_only), []
            full = p.standalone(question, history)
            if full != question:
                yield "understood", {"question": full}
            answer = None
            for name, value in p.steps(full, rules, private):
                if name == "answer":
                    answer, value = value, value.to_dict()
                told.append((name, value))
                yield name, value
            _count("ask", answer.status, answer.claims, answer.rejected)
            if compare and p.llm:
                yield "comparing", {}
                told.append(("others", p.without_checks(full, answer.passages)))
                yield told[-1]
            complete = answer.model or answer.status == "refused"
            # Never an answer from private documents: the next person may not have the right to read it
            public = private is None and rules and not history
            if complete and public and None not in (dict(told).get("others") or {}).values():
                with self.memory_lock:
                    self.memory[(question.lower(), compare)] = told
                    while len(self.memory) > REMEMBERED:
                        self.memory.popitem(last=False)
        finally:
            self.slots.release()

    def work(self, task: str) -> Events:
        self._slot()
        try:
            for name, value in self.agent.run(task):
                if name == "report":
                    _count(
                        "agent",
                        "empty" if value["note"] else "report",
                        value["claims"],
                        value["removed"],
                    )
                yield name, value | {"markdown": markdown(value)} if name == "report" else value
        finally:
            self.slots.release()


def _count(kind: str, outcome: str, kept: list, removed: list) -> None:
    ASSISTANT.labels(kind, outcome).inc()
    CLAIMS.labels(kind, "kept").inc(len(kept))
    CLAIMS.labels(kind, "removed").inc(len(removed))


@lru_cache(maxsize=1)
def assistant() -> Assistant | None:
    """None when it is turned off or the search models are missing: the rest works without it."""
    cfg = Settings()
    if not get_settings().assistant:
        return None
    if not (cfg.model_dir / "reranker" / "model.onnx").exists():
        log.warning("The assistant is off: run python scripts/fetch_models.py")
        return None
    llm = from_env(cfg.model_dir)
    if get_settings().offline and (names := models_outside(llm)):
        raise RuntimeError(f"LAB_OFFLINE is on, but this model is outside the network: {names}")
    return Assistant(llm)


def line(event: str, data: Any) -> bytes:
    return (json.dumps({"event": event, "data": data}, ensure_ascii=False) + "\n").encode()
