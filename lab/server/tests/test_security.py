from datetime import timedelta

import pytest
from conftest import PASSWORD, Person
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from aerotrace_lab.db import get_engine, now
from aerotrace_lab.main import app
from aerotrace_lab.models import ApiToken, LoginSession, User
from aerotrace_lab.settings import Settings

PUBLIC = {
    "/api/auth/login",
    "/api/auth/demo",
    "/api/auth/invite",
    "/api/auth/accept",
    "/api/health",
}


def all_routes(routes):
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        elif getattr(r, "original_router", None):
            yield from all_routes(r.original_router.routes)


def test_every_route_needs_a_login():
    """Catches a new endpoint that forgets its access check."""
    c, checked = TestClient(app), 0
    for r in all_routes(app.routes):
        if not r.path.startswith("/api/") or r.path in PUBLIC or "{path" in r.path:
            continue
        url = r.path.replace("{", "").replace("}", "")
        for method in r.methods:
            assert c.request(method, url).status_code == 401, f"{method} {r.path}"
            checked += 1
    assert checked > 35


def test_outsider_sees_nothing(world, login):
    ada, eve = login("ada"), login("eve")
    set_id = ada.call(
        "POST", world["one"] + "/question-sets", json={"name": "S", "jsonl": ""}
    ).json()["id"]
    assert eve.call("GET", world["one"] + "/overview").status_code == 404
    # The object identifier of workspace One used through Eve's own workspace:
    assert eve.call("GET", f"{world['two']}/question-sets/{set_id}").status_code == 404


def test_roles(world, login):
    bob, cy = login("bob"), login("cy")
    new_set = {"name": "S"}
    assert cy.call("GET", world["one"] + "/question-sets").status_code == 200
    assert cy.call("POST", world["one"] + "/question-sets", json=new_set).status_code == 403
    assert bob.call("POST", world["one"] + "/question-sets", json=new_set).status_code == 201
    invite = {"email": "x@example.org", "role": "owner"}
    assert bob.call("POST", world["one"] + "/invites", json=invite).status_code == 403
    assert bob.call("GET", world["one"] + "/activity").status_code == 403


def test_csrf_token_and_origin(world, login):
    ada, body = login("ada"), {"name": "S"}
    url = world["one"] + "/question-sets"
    assert ada.http.post(url, json=body).status_code == 403
    assert (
        ada.call("POST", url, json=body, headers={"origin": "https://evil.example"}).status_code
        == 403
    )
    assert ada.call("POST", url, json=body).status_code == 201


def test_login_is_throttled_and_does_not_reveal_accounts(world):
    c = TestClient(app)
    answers = {
        c.post("/api/auth/login", json={"email": e, "password": "wrong"}).text
        for e in ("ada@example.org", "nobody@example.org")
    }
    assert len(answers) == 1
    for _ in range(7):
        c.post("/api/auth/login", json={"email": "ada@example.org", "password": "wrong"})
    assert (
        c.post(
            "/api/auth/login", json={"email": "ada@example.org", "password": PASSWORD}
        ).status_code
        == 429
    )


def test_cookie_flags(world):
    r = TestClient(app).post(
        "/api/auth/login", json={"email": "ada@example.org", "password": PASSWORD}
    )
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_session_expiry_and_deactivated_account(world, login):
    ada, bob = login("ada"), login("bob")
    with Session(get_engine()) as db:
        ada_id = db.scalar(select(User.id).where(User.email == "ada@example.org"))
        db.execute(
            update(LoginSession)
            .where(LoginSession.user_id == ada_id)
            .values(last_seen_at=now() - timedelta(hours=13))
        )
        db.execute(update(User).where(User.email == "bob@example.org").values(is_active=False))
        db.commit()
    assert ada.call("GET", "/api/auth/me").status_code == 401
    assert bob.call("GET", "/api/auth/me").status_code == 401


def test_password_change_closes_other_sessions(world, login):
    here, elsewhere = login("ada"), login("ada")
    bad = here.call("POST", "/api/auth/password", json={"current": PASSWORD, "new": "short"})
    assert bad.status_code == 422
    ok = here.call(
        "POST", "/api/auth/password", json={"current": PASSWORD, "new": "granite-Falcon-77-sky"}
    )
    assert ok.status_code == 204
    assert here.call("GET", "/api/auth/me").status_code == 200
    assert elsewhere.call("GET", "/api/auth/me").status_code == 401


def test_logout_kills_the_session_on_the_server(world, login):
    ada = login("ada")
    stolen = dict(ada.http.cookies)
    ada.call("POST", "/api/auth/logout")
    assert TestClient(app, cookies=stolen).get("/api/auth/me").status_code == 401


def test_invite_works_once(world, login):
    ada = login("ada")
    link = ada.call(
        "POST", world["one"] + "/invites", json={"email": "New@example.org", "role": "viewer"}
    ).json()["link"]
    token, c = link.split("#")[1], TestClient(app)
    assert c.post("/api/auth/invite", json={"token": token}).json()["email"] == "new@example.org"
    body = {"token": token, "name": "New", "password": PASSWORD}
    r = c.post("/api/auth/accept", json=body)
    assert r.status_code == 200 and r.json()["workspaces"][0]["role"] == "viewer"
    assert TestClient(app).post("/api/auth/accept", json=body).status_code == 404


def test_invite_cannot_take_over_an_existing_account(world, login):
    eve = login("eve")
    link = eve.call(
        "POST", world["two"] + "/invites", json={"email": "ada@example.org", "role": "viewer"}
    ).json()["link"]
    body = {"token": link.split("#")[1], "name": "x", "password": "granite-Falcon-77-sky"}
    assert TestClient(app).post("/api/auth/accept", json=body).status_code == 401
    assert Person("ada@example.org")  # the old password still works


def test_last_owner_cannot_leave(world, login):
    ada = login("ada")
    me = next(
        m
        for m in ada.call("GET", world["one"] + "/members").json()["members"]
        if m["role"] == "owner"
    )
    assert ada.call("DELETE", f"{world['one']}/members/{me['id']}").status_code == 409
    assert (
        ada.call("PATCH", f"{world['one']}/members/{me['id']}", json={"role": "viewer"}).status_code
        == 409
    )


def test_api_token_scope_expiry_and_storage(world, login):
    ada, bob = login("ada"), login("bob")
    made = bob.call("POST", world["one"] + "/tokens", json={"name": "Kaggle"}).json()
    c, head = TestClient(app), {"authorization": f"Bearer {made['token']}"}
    url = "/api/ingest/experiments/nothing/results"
    assert (
        c.post(url, content=b"{}", headers=head).status_code == 404
    )  # accepted, no such experiment
    assert (
        c.get(world["one"] + "/overview", headers=head).status_code == 401
    )  # good for uploads only
    with Session(get_engine()) as db:
        t = db.scalar(select(ApiToken))
        assert made["token"] not in (t.token_hash, t.prefix)
    # Losing the role disables the tokens
    member = next(
        m
        for m in ada.call("GET", world["one"] + "/members").json()["members"]
        if m["name"] == "Bob"
    )
    ada.call("DELETE", f"{world['one']}/members/{member['id']}")
    assert c.post(url, content=b"{}", headers=head).status_code == 401


def test_headers_and_no_server_details(world):
    r = TestClient(app).get("/api/health")
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert "unsafe" not in r.headers["content-security-policy"]
    assert (
        r.headers["x-content-type-options"] == "nosniff"
        and r.headers["cache-control"] == "no-store"
    )


def test_large_bodies_are_refused(world, login):
    ada = login("ada")
    r = ada.call("POST", world["one"] + "/question-sets", content=b"x" * (7 * 1024 * 1024))
    assert r.status_code == 413


@pytest.mark.parametrize(
    "path", ["/../../etc/passwd", "/assets/../../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd"]
)
def test_path_traversal(path):
    assert "root:" not in TestClient(app).get(path).text


@pytest.mark.parametrize("bad", [
    {"public_url": "http://lab.example", "database_url": "postgresql://x", "secret_key": "k" * 40},
    {"public_url": "https://lab.example", "database_url": "sqlite:///x.db", "secret_key": "k" * 40},
        {"public_url": "https://lab.example", "database_url": "postgresql://x"},
])  # fmt: skip
def test_unsafe_production_settings_stop_startup(bad):
    with pytest.raises(ValueError):
        Settings(env="production", **bad)
