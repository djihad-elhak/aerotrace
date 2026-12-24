import csv
import io
import json
import time

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_research import GOOD, lab, results, upload  # noqa: F401

from aerotrace_lab import two_factor
from aerotrace_lab.db import get_engine
from aerotrace_lab.main import app
from aerotrace_lab.models import User


def test_rfc_6238_vectors():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert [two_factor.code_at(secret, t // 30) for t in (59, 1111111109, 20000000000)] == [
        "287082",
        "081804",
        "353130",
    ]


@pytest.fixture
def protected(world, login):
    ada = login("ada")
    made = ada.call("POST", "/api/auth/two-factor/setup", json={"password": PASSWORD}).json()
    step = int(time.time()) // 30
    r = ada.call(
        "POST",
        "/api/auth/two-factor/enable",
        json={"code": two_factor.code_at(made["secret"], step - 1)},
    )
    assert r.status_code == 200, r.text
    return ada, made["secret"], step, r.json()["recovery_codes"]


def sign_in(**kw):
    return TestClient(app).post(
        "/api/auth/login", json={"email": "ada@example.org", "password": PASSWORD} | kw
    )


def test_password_alone_is_not_enough(protected):
    r = sign_in()
    assert r.json() == {"needs_code": True} and "set-cookie" not in r.headers
    assert sign_in(code="000000").status_code == 401
    assert sign_in(password="wrong", code="000000").status_code == 401


def test_a_code_works_once(protected):
    _, secret, step, _ = protected
    code = two_factor.code_at(secret, step)
    assert sign_in(code=code).status_code == 200
    assert sign_in(code=code).status_code == 401


def test_recovery_code_works_once(protected):
    code = protected[3][0]
    assert sign_in(code=code).status_code == 200
    assert sign_in(code=code).status_code == 401


def test_secret_is_encrypted_and_codes_are_hashed(protected):
    _, secret, _, codes = protected
    with Session(get_engine()) as db:
        u = db.scalar(select(User).where(User.email == "ada@example.org"))
        assert secret not in u.totp_secret and codes[0] not in u.recovery_codes


def test_guessing_codes_is_throttled(protected):
    assert [sign_in(code="111111").status_code for _ in range(9)][-1] == 429


def test_invitation_does_not_bypass_the_code(protected, world, login):
    link = (
        login("eve")
        .call(
            "POST", world["two"] + "/invites", json={"email": "ada@example.org", "role": "viewer"}
        )
        .json()["link"]
    )
    body = {"token": link.split("#")[1], "name": "x", "password": PASSWORD}
    assert TestClient(app).post("/api/auth/accept", json=body).status_code == 401
    assert (
        TestClient(app).post("/api/auth/accept", json=body | {"code": protected[3][1]}).status_code
        == 200
    )


def test_turning_it_off_needs_password_and_code(protected):
    ada, secret, step, _ = protected
    url = "/api/auth/two-factor/disable"
    assert ada.call("POST", url, json={"password": PASSWORD, "code": "123456"}).status_code == 400
    assert (
        ada.call(
            "POST", url, json={"password": "x", "code": two_factor.code_at(secret, step)}
        ).status_code
        == 400
    )
    assert (
        ada.call(
            "POST", url, json={"password": PASSWORD, "code": two_factor.code_at(secret, step)}
        ).status_code
        == 204
    )
    assert sign_in().json()["user"]


def test_csv_cannot_run_formulas(lab):  # noqa: F811
    ada, _, _, experiment = lab
    url = experiment()
    upload(ada, url, results(GOOD | {"Q1": '=HYPERLINK("http://evil")'}))
    rows = list(
        csv.DictReader(io.StringIO(ada.call("GET", url + "/results.csv").text.lstrip("\ufeff")))
    )
    assert rows[0]["answer"].startswith("'=") and len(rows) == 3
    out = ada.call("GET", url + "/outcomes").json()["rows"]
    assert [list(r["outcomes"].values())[0] for r in out] == ["wrong", "wrong", "refused"]
    assert json.dumps(out)
