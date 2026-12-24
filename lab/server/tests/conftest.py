import os
import tempfile

# Set before the application is imported. LAB_TEST_DATABASE_URL runs the suite on PostgreSQL.
os.environ["LAB_DATABASE_URL"] = os.environ.get(
    "LAB_TEST_DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db"
)

os.environ["LAB_ASSISTANT"] = "false"  # its own tests plug in a scripted model

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from aerotrace_lab.db import Base, get_engine
from aerotrace_lab.main import app
from aerotrace_lab.models import Membership, User, Workspace
from aerotrace_lab.security import hash_password

PASSWORD = "cobalt-Rivet-9041x"
HASH = hash_password(PASSWORD)


class Person:
    """A signed-in browser."""

    def __init__(self, email: str):
        self.http, self.email = TestClient(app), email
        r = self.http.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        self.csrf = r.json()["csrf_token"]

    def call(self, method: str, url: str, **kw):
        return self.http.request(
            method, url, headers={"x-csrf-token": self.csrf} | kw.pop("headers", {}), **kw
        )


@pytest.fixture(autouse=True)
def database():
    Base.metadata.drop_all(get_engine())
    Base.metadata.create_all(get_engine())


@pytest.fixture
def world():
    """Two workspaces. Ada owns the first; Bob researches and Cy views in it; Eve owns the other."""
    with Session(get_engine(), expire_on_commit=False) as db:
        w1, w2 = Workspace(name="One"), Workspace(name="Two")
        people = {
            n: User(email=f"{n}@example.org", name=n.title(), password_hash=HASH)
            for n in ("ada", "bob", "cy", "eve")
        }
        db.add_all([w1, w2, *people.values()])
        db.flush()
        for n, w, role in (
            ("ada", w1, "owner"),
            ("bob", w1, "researcher"),
            ("cy", w1, "viewer"),
            ("eve", w2, "owner"),
        ):
            db.add(Membership(user_id=people[n].id, workspace_id=w.id, role=role))
        db.commit()
        return {"one": f"/api/workspaces/{w1.id}", "two": f"/api/workspaces/{w2.id}"}


@pytest.fixture
def login():
    return lambda name: Person(f"{name}@example.org")
