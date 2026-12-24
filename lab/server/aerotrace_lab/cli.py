"""Administration from the server's command line. There is no public sign-up page."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .db import get_engine
from .models import (
    Experiment,
    LoginSession,
    Membership,
    Question,
    QuestionSet,
    Run,
    User,
    Workspace,
)
from .security import hash_password, password_problem
from .settings import SERVER_DIR, read_key_files

EXAMPLE_NOTES = [
    ("Does verification beat plain RAG?",
     "With the same small model, a relevance threshold and claim checks stop answers to questions the rules do not cover, without losing correct answers."),
    ("The same test with {model}",
     "A larger model writes more relevant claims, so AeroTrace gives more correct answers while still refusing what the rules do not cover."),
    ("The same test with {model}, free to refuse",
     "No hypothesis was written before this run. Unlike in the two others, the model was not forced to write at least one claim."),
]  # fmt: skip
EXAMPLE = SERVER_DIR.parents[1] / "eval"


def _password(email: str) -> str:
    """From LAB_ADMIN_PASSWORD (automation) or typed twice. Never a command-line argument."""
    read_key_files()
    if value := os.environ.get("LAB_ADMIN_PASSWORD"):
        first = value
    else:
        first = getpass.getpass("Password (12 characters or more): ")
        if first != getpass.getpass("Repeat it: "):
            sys.exit("The two passwords differ.")
    if problem := password_problem(first, email):
        sys.exit(problem)
    return first


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_DIR / "migrations"))
    command.upgrade(cfg, "head")


def create_owner(email: str, name: str, workspace: str) -> None:
    email = email.lower()
    with Session(get_engine()) as db:
        if db.scalar(select(User).where(User.email == email)):
            sys.exit("This account already exists.")
        user = User(email=email, name=name, password_hash=hash_password(_password(email)))
        space = Workspace(name=workspace)
        db.add_all([user, space])
        db.flush()
        db.add(Membership(user_id=user.id, workspace_id=space.id, role="owner"))
        db.commit()
    print(f"Account {email} created. It owns the workspace “{workspace}”.")


def first_setup(email: str) -> None:
    """Each step looks for its own result, so a setup that was stopped halfway can go on."""
    from .models import Document

    def missing(what) -> bool:
        with Session(get_engine()) as db:
            return not db.scalar(select(what).limit(1))

    if missing(User.id):
        create_owner(email, "Owner", "AeroTrace")
    if missing(QuestionSet.id):
        load_example(email)
    if missing(Document.id):
        load_documents(email)


def reset_password(email: str) -> None:
    with Session(get_engine()) as db:
        user = db.scalar(select(User).where(User.email == email.lower()))
        if not user:
            sys.exit("No such account.")
        user.password_hash = hash_password(_password(user.email))
        db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
        db.commit()
    print("Password changed. All sessions of this account were closed.")


def disable_two_factor(email: str) -> None:
    """For someone who lost both the phone and the recovery codes. Check who is asking first."""
    with Session(get_engine()) as db:
        user = db.scalar(select(User).where(User.email == email.lower()))
        if not user:
            sys.exit("No such account.")
        user.totp_secret, user.totp_enabled, user.recovery_codes = None, False, []
        db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
        db.commit()
    print("Two-factor login is off for this account. All its sessions were closed.")


def load_example(email: str) -> None:
    """Load the 114 questions and the measured test results that ship with AeroTrace."""
    from .importer import parse
    from .routers.experiments import _store

    with Session(get_engine()) as db:
        user = db.scalar(select(User).where(User.email == email.lower()))
        m = user and db.scalar(
            select(Membership).where(Membership.user_id == user.id, Membership.role == "owner")
        )
        if not m:
            sys.exit("Create the owner account first.")
        name = "Airworthiness questions"
        if db.scalar(
            select(QuestionSet).where(
                QuestionSet.workspace_id == m.workspace_id, QuestionSet.name == name
            )
        ):
            sys.exit("The example is already loaded.")
        from .db import now

        s = QuestionSet(workspace_id=m.workspace_id, name=name, created_by=user.id, locked_at=now(),
                        description="Written from randomly sampled passages of 14 CFR. Not yet reviewed by an aviation expert.")  # fmt: skip
        db.add(s)
        db.flush()
        for line in (EXAMPLE / "questions.jsonl").read_text("utf-8").splitlines():
            q = json.loads(line)
            db.add(Question(question_set_id=s.id, key=q["id"], text=q["question"], citation=q["gold"],
                            facts=q["facts"], split=q["split"]))  # fmt: skip
        db.flush()
        questions = {
            q.key: q
            for q in db.scalars(
                select(Question).where(Question.question_set_id == s.id, Question.split == "test")
            )
        }
        files = sorted(
            (EXAMPLE / "results").glob("answers_test_*.json"),
            key=lambda f: float(re.search(r"([\d.]+)B", f.name)[1]),  # smallest model first
        )
        for n, path in enumerate(files):
            raw = path.read_bytes()
            file = parse(raw, 20_000)
            file.systems = [x for x in file.systems if x.system != "aerotrace+source"]
            name, hypothesis = EXAMPLE_NOTES[min(n, len(EXAMPLE_NOTES) - 1)]
            e = Experiment(
                workspace_id=m.workspace_id, question_set_id=s.id, split="test", name=name.format(model=file.model),
                model=file.model, created_by=user.id, created_at=now() + timedelta(seconds=n), hypothesis=hypothesis,
                config={"passages": 5, "candidates": 30, "refusal_threshold": 0.25, "min_support": 0.6, "hardware": "2 T4 GPUs" if "8B" in file.model else "2 CPU cores"},
                runs=[Run(system=x.system, position=i) for i, x in enumerate(file.systems)],
            )  # fmt: skip
            db.add(e)
            db.flush()
            for r, x in zip(e.runs, file.systems, strict=True):
                _store(db, r, x, questions, hashlib.sha256(raw).hexdigest(), file.model)
        _load_final_test(db, m.workspace_id, user.id, now() + timedelta(seconds=len(files)))
        db.commit()
    print(f"Example loaded: 2 question sets and {len(files) + 1} finished experiment(s).")


def _load_final_test(db: Session, workspace_id: str, user_id: str, at: datetime) -> None:
    """149 new questions, frozen before the run. See eval/PROTOCOL_V2.md and eval/FINAL_TEST.md."""
    from .importer import parse
    from .routers.experiments import _store

    s = QuestionSet(workspace_id=workspace_id, name="Final test questions", created_by=user_id, locked_at=at,
                    description="149 new questions, frozen before any model answered them. Written and reviewed by an AI, not yet by an aviation expert.")  # fmt: skip
    db.add(s)
    db.flush()
    for line in (EXAMPLE / "questions_v2.jsonl").read_text("utf-8").splitlines():
        q = json.loads(line)
        db.add(Question(question_set_id=s.id, key=q["id"], text=q["question"], citation=q["gold"],
                        facts=q["facts"], split="test"))  # fmt: skip
    db.flush()
    questions = {
        q.key: q for q in db.scalars(select(Question).where(Question.question_set_id == s.id))
    }
    raw = (EXAMPLE / "results" / "final_test_platform.json").read_bytes()
    file = parse(raw, 20_000)
    e = Experiment(
        workspace_id=workspace_id, question_set_id=s.id, split="test", name="Final test on new questions",
        model=file.model, created_by=user_id, created_at=at,
        hypothesis="AeroTrace gives fewer false answers than plain RAG that is told it may refuse, without losing correct answers.",
        conclusion="Not confirmed. Plain RAG that may refuse gave 5 false answers out of 60, AeroTrace 17, with the same number of correct answers. "
                   "AeroTrace failed because it showed the closest passage when no sentence passed its checks, and because its prompt did not allow the model to refuse. "
                   "'AeroTrace, corrected' has both changes. It was scored afterwards from the same saved outputs, so it still needs a test on new questions.",
        config={"passages": 5, "candidates": 30, "refusal_threshold": 0.25, "min_support": 0.6, "hardware": "2 T4 GPUs"},
        runs=[Run(system=x.system, position=i) for i, x in enumerate(file.systems)],
    )  # fmt: skip
    db.add(e)
    db.flush()
    for r, x in zip(e.runs, file.systems, strict=True):
        _store(db, r, x, questions, hashlib.sha256(raw).hexdigest(), file.model)


def load_documents(email: str) -> None:
    """The two invented documents of the demo, open to the whole workspace."""
    from aerotrace.config import Settings as Core
    from aerotrace.index import Encoder

    from .library import passages, read_pdf
    from .models import Document, DocumentReader

    cfg = Core()
    if not (cfg.model_dir / "minilm" / "model.onnx").exists():
        print("Documents skipped: run python scripts/fetch_models.py first.")
        return
    encoder = Encoder(cfg.model_dir / "minilm")
    with Session(get_engine()) as db:
        m = db.scalar(select(Membership).join(User).where(User.email == email.lower(),
                                                          Membership.role == "owner"))  # fmt: skip
        if not m:
            sys.exit("Create the owner account first.")
        files = sorted((cfg.corpus_dir.parent / "demo" / "documents").glob("*.pdf"))
        for f in files:
            pages = read_pdf(f.read_bytes())
            d = Document(workspace_id=m.workspace_id, created_by=m.user_id, name=f.stem,
                         pages=len(pages), empty_pages=[], everyone=True)  # fmt: skip
            db.add(d)
            db.flush()
            for p in passages(encoder, d.name, pages):
                p.document_id = d.id
                db.add(p)
            db.add(DocumentReader(document_id=d.id, user_id=m.user_id))
        db.commit()
    print(f"{len(files)} invented documents loaded.")


def load_demo() -> None:
    """Fill an empty throwaway database: a guest who can only read, and the published results.

    The hosted demo gets a new database each time it wakes. The same contents get the same ids,
    so a link to a page of the demo, and a tab left open, still work afterwards.
    """
    from .models import repeatable_ids

    with repeatable_ids("aerotrace public demo"):
        _load_demo()


def _load_demo() -> None:
    from .routers.auth import DEMO_GUEST
    from .security import new_token
    from .settings import get_settings

    if not get_settings().demo:
        sys.exit("Set LAB_DEMO=true. This command is for the public demo only.")
    owner = "owner@demo.example.org"
    with Session(get_engine()) as db:
        if db.scalar(select(User.id).limit(1)):
            sys.exit("The database is not empty.")
        space = Workspace(name="Public demo")
        # Nobody knows these passwords, and the demo refuses password sign-in anyway
        people = [
            User(email=e, name=n, password_hash=hash_password(new_token()))
            for e, n in ((owner, "AeroTrace"), (DEMO_GUEST, "Guest"))
        ]
        db.add_all([space, *people])
        db.flush()
        for user, role in zip(people, ("owner", "viewer"), strict=True):
            db.add(Membership(user_id=user.id, workspace_id=space.id, role=role))
        db.commit()
    load_example(owner)
    load_documents(owner)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="aerotrace-lab")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="create or update the database")
    o = sub.add_parser("create-owner", help="create the first account and its workspace")
    o.add_argument("email")
    o.add_argument("--name", required=True)
    o.add_argument("--workspace", default="AeroTrace")
    r = sub.add_parser("reset-password")
    r.add_argument("email")
    t = sub.add_parser("disable-two-factor", help="for a lost phone")
    t.add_argument("email")
    e = sub.add_parser("load-example", help="load the published questions and results")
    e.add_argument("email")
    ld = sub.add_parser("load-documents", help="load two invented documents, to try the feature")
    ld.add_argument("email")
    sub.add_parser("load-demo", help="fill the throwaway database of a public demo")
    f = sub.add_parser("first-setup", help="first account, results, documents. Runs once")
    f.add_argument("email")
    d = sub.add_parser(
        "prepare-database", help="create or update it, with a limited role for the website"
    )
    d.add_argument("--app-role", required=True)
    d.add_argument(
        "--app-id", default="", help="object id of its Azure identity, to create the role"
    )
    sub.add_parser("check-access", help="try what the website must not be able to do")
    c = sub.add_parser("check-offline", help="try to reach the internet: it must fail")
    c.add_argument("--wait", action="store_true", help="wait until every way out is closed")
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8080)
    a = p.parse_args(argv)
    if a.cmd == "migrate":
        migrate()
    elif a.cmd == "create-owner":
        create_owner(a.email, a.name, a.workspace)
    elif a.cmd == "reset-password":
        reset_password(a.email)
    elif a.cmd == "disable-two-factor":
        disable_two_factor(a.email)
    elif a.cmd == "load-example":
        load_example(a.email)
    elif a.cmd == "load-documents":
        load_documents(a.email)
    elif a.cmd == "load-demo":
        load_demo()
    elif a.cmd == "first-setup":
        first_setup(a.email)
    elif a.cmd == "prepare-database":
        from . import rights

        rights.create_database(a.app_role, a.app_id)
        migrate()
        rights.give_rights(a.app_role)
        print("Database ready.")
    elif a.cmd == "check-access":
        from . import access

        sys.exit(access.main())
    elif a.cmd == "check-offline":
        from . import offline

        sys.exit(offline.wait_closed() if a.wait else offline.main())
    else:
        import uvicorn

        from .metrics import start_server
        from .settings import get_settings

        start_server(get_settings().metrics_port)

        uvicorn.run("aerotrace_lab.main:app", host=a.host, port=a.port, server_header=False)


if __name__ == "__main__":
    main()
