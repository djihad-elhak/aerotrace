"""Who may do what in the database.

Two roles. One changes the structure, during an update, and does not run otherwise. The website
has the other: it reads and writes rows, but cannot create, change or drop a table, and it can add
to the activity log without being able to rewrite it.
"""

from __future__ import annotations

import re

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from .settings import get_settings

APPEND_ONLY, READ_ONLY = ("audit_events",), ("alembic_version",)


def _engine(database: str | None = None):
    from .azure_login import give_token

    cfg = get_settings()
    url = make_url(cfg.database_url)
    e = create_engine(url.set(database=database) if database else url, isolation_level="AUTOCOMMIT")
    if cfg.database_login == "azure":
        event.listen(e, "do_connect", give_token)
    return e


def create_database(role: str, object_id: str = "") -> None:
    """The database, and the role of the website. Can be repeated."""
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,62}", role):
        raise ValueError("A role is written with small letters, digits and hyphens")
    name = make_url(get_settings().database_url).database
    with _engine("postgres").connect() as c:
        if not c.scalar(text("select 1 from pg_database where datname = :n"), {"n": name}):
            c.execute(text(f'create database "{name}"'))
        if not c.scalar(text("select 1 from pg_roles where rolname = :r"), {"r": role}):
            if not object_id:
                raise ValueError(f"The role {role} does not exist, and no --app-id was given")
            c.execute(
                text("select * from pg_catalog.pgaadauth_create_principal_with_oid"
                     "(:r, :o, 'service', false, false)"), {"r": role, "o": object_id})  # fmt: skip


def give_rights(role: str) -> None:
    name = make_url(get_settings().database_url).database
    rows = "select, insert, update, delete"
    with _engine().connect() as c:
        for q in (
            f'revoke all on database "{name}" from public',
            f'grant connect on database "{name}" to "{role}"',
            "revoke all on schema public from public",
            f'grant usage on schema public to "{role}"',
            f'grant {rows} on all tables in schema public to "{role}"',
            f'grant usage, select on all sequences in schema public to "{role}"',
            *(f'revoke update, delete on {t} from "{role}"' for t in APPEND_ONLY),
            *(f'revoke insert, update, delete on {t} from "{role}"' for t in READ_ONLY),
        ):
            c.execute(text(q))


FORBIDDEN = [
    ("create a table", "create table intruder (id int)"),
    ("drop the documents", "drop table documents cascade"),
    ("rewrite the activity log", "update audit_events set action = 'nothing'"),
    ("empty the activity log", "delete from audit_events"),
    ("make itself an administrator", "create role intruder superuser"),
]


def attempts() -> list[tuple[str, bool]]:
    """Tries, as the website, what the website must not be able to do. Everything is rolled back."""
    out, e = [], _engine().execution_options(isolation_level="READ COMMITTED")
    for name, sql in FORBIDDEN:
        with e.connect() as c:
            try:
                c.execute(text(sql))
                done = True
            except DBAPIError as x:
                if (
                    getattr(x.orig, "sqlstate", "") != "42501"
                ):  # "insufficient privilege", nothing else
                    raise
                done = False
            c.rollback()
        out.append((name, done))
    return out
