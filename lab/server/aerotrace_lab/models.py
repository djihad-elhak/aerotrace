"""Database schema. Everything a researcher creates belongs to exactly one workspace."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from itertools import count
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, UTCDateTime, now

ROLES = ("viewer", "researcher", "owner")
VERDICTS = ("correct", "partial", "incorrect", "unsure")


_repeatable: Iterator[str] | None = None


def new_id() -> str:
    return next(_repeatable) if _repeatable else str(uuid.uuid4())


@contextmanager
def repeatable_ids(name: str) -> Iterator[None]:
    """Ids that are the same on every run. For the public demo only: they can be guessed."""
    global _repeatable
    root = uuid.uuid5(uuid.NAMESPACE_DNS, name)
    _repeatable = (str(uuid.uuid5(root, str(n))) for n in count())
    try:
        yield
    finally:
        _repeatable = None


def pk() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=new_id)


def fk(target: str, ondelete: str = "CASCADE", **kw) -> Mapped[Any]:
    return mapped_column(String(36), ForeignKey(target, ondelete=ondelete), index=True, **kw)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored in lower case
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(default=True)
    totp_secret: Mapped[str | None] = mapped_column(Text, nullable=True)  # encrypted
    totp_enabled: Mapped[bool] = mapped_column(default=False)
    totp_last_step: Mapped[int] = mapped_column(BigInteger, default=0)  # a code works once
    recovery_codes: Mapped[list[str]] = mapped_column(JSON, default=list)  # digests
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)


class LoginSession(Base):
    __tablename__ = "login_sessions"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = fk("users.id")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    user_agent: Mapped[str] = mapped_column(String(200), default="")
    address: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    user: Mapped[User] = relationship()


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(80))
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    __table_args__ = (Index("ix_login_attempts_key_at", "key", "at"),)


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)


class Membership(Base):
    __tablename__ = "memberships"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = fk("workspaces.id")
    user_id: Mapped[str] = fk("users.id")
    role: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    user: Mapped[User] = relationship()
    workspace: Mapped[Workspace] = relationship()
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id"),
        CheckConstraint("role IN ('viewer','researcher','owner')", name="ck_membership_role"),
    )


class Invite(Base):
    __tablename__ = "invites"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = fk("workspaces.id")
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[str | None] = fk("users.id", "SET NULL", nullable=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    workspace: Mapped[Workspace] = relationship()


class ApiToken(Base):
    """Lets a notebook upload results to one workspace. It can do nothing else."""

    __tablename__ = "api_tokens"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = fk("workspaces.id")
    created_by: Mapped[str] = fk("users.id")
    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    creator: Mapped[User] = relationship()


class QuestionSet(Base):
    __tablename__ = "question_sets"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = fk("workspaces.id")
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str | None] = fk("users.id", "SET NULL", nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    # Set when the first experiment uses the set: from then on the questions cannot change.
    locked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    __table_args__ = (UniqueConstraint("workspace_id", "name"),)


class Question(Base):
    __tablename__ = "questions"
    id: Mapped[str] = pk()
    question_set_id: Mapped[str] = fk("question_sets.id")
    key: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    citation: Mapped[str | None] = mapped_column(String(64), nullable=True)  # None: unanswerable
    facts: Mapped[list[str]] = mapped_column(JSON, default=list)
    split: Mapped[str] = mapped_column(String(20), default="test")
    __table_args__ = (UniqueConstraint("question_set_id", "key"),)


class Experiment(Base):
    __tablename__ = "experiments"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = fk("workspaces.id")
    question_set_id: Mapped[str] = fk("question_sets.id", "RESTRICT")
    split: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    hypothesis: Mapped[str] = mapped_column(Text, default="")
    conclusion: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(120))
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_by: Mapped[str | None] = fk("users.id", "SET NULL", nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    question_set: Mapped[QuestionSet] = relationship()
    creator: Mapped[User | None] = relationship()
    runs: Mapped[list[Run]] = relationship(
        back_populates="experiment", order_by="Run.position", passive_deletes=True
    )


class Run(Base):
    """One system evaluated on one split. Results arrive once and are never overwritten."""

    __tablename__ = "runs"
    id: Mapped[str] = pk()
    experiment_id: Mapped[str] = fk("experiments.id")
    system: Mapped[str] = mapped_column(String(60))
    position: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="awaiting")
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    reported_model: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )  # as the file says
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    experiment: Mapped[Experiment] = relationship(back_populates="runs")
    __table_args__ = (
        UniqueConstraint("experiment_id", "system"),
        CheckConstraint("status IN ('awaiting','complete')", name="ck_run_status"),
    )


class RunItem(Base):
    __tablename__ = "run_items"
    id: Mapped[str] = pk()
    run_id: Mapped[str] = fk("runs.id")
    question_id: Mapped[str] = fk("questions.id", "RESTRICT")
    answered: Mapped[bool]
    correct: Mapped[bool | None] = mapped_column(nullable=True)  # None for unanswerable questions
    answer: Mapped[str] = mapped_column(Text, default="")
    claims: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    latency_ms: Mapped[float | None] = mapped_column(nullable=True)
    question: Mapped[Question] = relationship()
    __table_args__ = (UniqueConstraint("run_id", "question_id"),)


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[str] = pk()
    run_item_id: Mapped[str] = fk("run_items.id")
    user_id: Mapped[str] = fk("users.id")
    verdict: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now, onupdate=now)
    user: Mapped[User] = relationship()
    __table_args__ = (UniqueConstraint("run_item_id", "user_id"),)


class AgentReport(Base):
    """What an agent found. A draft until a person with the right role approves it."""

    __tablename__ = "agent_reports"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = fk("workspaces.id")
    created_by: Mapped[str | None] = fk("users.id", "SET NULL", nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now, index=True)
    task: Mapped[str] = mapped_column(Text)
    body: Mapped[dict[str, Any]] = mapped_column(JSON)
    approved_by: Mapped[str | None] = mapped_column(String(100), nullable=True)  # name, as text
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class AssistantUse(Base):
    """How much each person used the language model today. Never what they asked."""

    __tablename__ = "assistant_uses"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(80), index=True)
    calls: Mapped[int]
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=now, index=True)


class Document(Base):
    """A private document. Only its text is kept, never the file."""

    __tablename__ = "documents"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = fk("workspaces.id")
    created_by: Mapped[str | None] = fk("users.id", "SET NULL", nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    name: Mapped[str] = mapped_column(String(150))
    pages: Mapped[int]
    empty_pages: Mapped[list[int]] = mapped_column(
        JSON, default=list
    )  # no text found: not searched
    everyone: Mapped[bool] = mapped_column(default=False)  # the whole workspace may read it
    creator: Mapped[User | None] = relationship()


class DocumentReader(Base):
    """A person who may read one document. The uploader is always on the list."""

    __tablename__ = "document_readers"
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class DocumentPassage(Base):
    __tablename__ = "document_passages"
    id: Mapped[str] = pk()
    document_id: Mapped[str] = fk("documents.id")
    position: Mapped[int]
    page: Mapped[int]
    heading: Mapped[str] = mapped_column(String(100), default="")
    text: Mapped[str] = mapped_column(Text)
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # 384 numbers of 32 bits
    __table_args__ = (UniqueConstraint("document_id", "position"),)


class TraceDecision(Base):
    """What a person said about a suggested link between a test and a requirement."""

    __tablename__ = "trace_decisions"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = fk("workspaces.id")
    test_document: Mapped[str] = fk("documents.id")
    test: Mapped[str] = mapped_column(String(60))
    requirement_document: Mapped[str] = fk("documents.id")
    requirement: Mapped[str] = mapped_column(String(60))
    confirmed: Mapped[bool]
    by: Mapped[str] = mapped_column(String(100))  # name, as text
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    __table_args__ = (
        UniqueConstraint("test_document", "test", "requirement_document", "requirement"),
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    workspace_id: Mapped[str | None] = fk("workspaces.id", nullable=True)
    actor: Mapped[str] = mapped_column(String(254))  # kept as text: survives account deletion
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str] = mapped_column(String(200), default="")
    address: Mapped[str] = mapped_column(String(64), default="")
