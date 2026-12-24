import os
import sqlite3
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY
from sqlalchemy import select
from sqlalchemy.orm import Session

from aerotrace_lab import cli
from aerotrace_lab.db import get_engine
from aerotrace_lab.main import app
from aerotrace_lab.models import LoginSession
from aerotrace_lab.settings import Settings, get_settings


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo", True)
    cli.load_demo()
    http = TestClient(app)
    r = http.post("/api/auth/demo")
    assert r.status_code == 200, r.text
    http.headers["x-csrf-token"] = r.json()["csrf_token"]
    return http, r.json()


def test_the_guest_sees_the_results(demo):
    http, me = demo
    ws = me["workspaces"][0]
    assert ws["role"] == "viewer"
    assert len(http.get(f"/api/workspaces/{ws['id']}/experiments").json()) >= 2
    assert http.get("/api/regulations/sections/25.1309").status_code == 200


def test_the_guest_changes_nothing(demo):
    http, me = demo
    ws = me["workspaces"][0]["id"]
    for method, url in [("POST", "/api/auth/password"), ("POST", "/api/auth/login"),
                        ("POST", "/api/auth/two-factor/setup"), ("GET", "/api/auth/sessions"),
                        ("POST", f"/api/workspaces/{ws}/experiments"),
                        ("DELETE", "/api/auth/sessions/x")]:  # fmt: skip
        r = http.request(method, url, json={} if method == "POST" else None)
        assert (r.status_code, r.json()["detail"]) == (403, "This public demo is read-only."), url


def test_nothing_is_kept_about_visitors(demo):
    with Session(get_engine()) as db:
        s = db.scalars(select(LoginSession)).all()
    assert [(x.address, x.user_agent) for x in s] == [("", "")]


def test_without_demo_mode_there_is_no_guest(world):
    assert TestClient(app).post("/api/auth/demo").status_code == 404
    assert TestClient(app).get("/api/health").json() == {"status": "ok", "demo": False}


def test_only_the_demo_may_use_sqlite_in_production():
    ok = {"env": "production", "public_url": "https://x.example.org", "secret_key": "k" * 32,
          "database_url": "sqlite:////tmp/lab.db"}  # fmt: skip
    assert Settings(**ok, demo=True).production
    with pytest.raises(ValueError, match="PostgreSQL"):
        Settings(**ok)


def test_metrics_use_route_templates_not_ids(world):
    TestClient(app).get("/api/regulations/sections/25.1309")
    labels = {"method": "GET", "route": "/api/regulations/sections/{section_id}", "status": "401"}
    assert REGISTRY.get_sample_value("lab_http_requests_total", labels) >= 1


def test_links_into_the_demo_survive_a_restart(demo, tmp_path):
    """The hosted demo wakes with a new database. Its pages must keep their addresses."""
    http, me = demo
    ws = me["workspaces"][0]["id"]
    here = {ws} | {e["id"] for e in http.get(f"/api/workspaces/{ws}/experiments").json()}
    here |= {d["id"] for d in http.get(f"/api/workspaces/{ws}/documents").json()["documents"]}
    file = tmp_path / "again.db"
    env = os.environ | {"LAB_DEMO": "true", "LAB_DATABASE_URL": f"sqlite:///{file}"}
    for cmd in ("migrate", "load-demo"):
        subprocess.run([sys.executable, "-m", "aerotrace_lab.cli", cmd], env=env, check=True)
    with sqlite3.connect(file) as again:
        there = {
            x
            for t in ("workspaces", "experiments", "documents")
            for (x,) in again.execute(f"select id from {t}")
        }  # noqa: S608
    assert here == there


def test_ids_are_random_again_after_the_demo_is_loaded(demo):
    from aerotrace_lab.models import new_id

    assert new_id()[14] == "4"
