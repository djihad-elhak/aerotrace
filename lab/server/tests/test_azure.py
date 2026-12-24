"""Sign-in without a password, keys from files, and the limited role of the website."""

import os
import re

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from aerotrace_lab import azure_login, cli, rights
from aerotrace_lab.db import get_engine
from aerotrace_lab.settings import get_settings, read_key_files

URL = os.environ.get("LAB_TEST_DATABASE_URL", "")


@pytest.fixture
def entra(monkeypatch, tmp_path):
    proof = tmp_path / "proof"
    proof.write_text("proof-1")
    for k, v in {
        "AZURE_AUTHORITY_HOST": "https://login.example/",
        "AZURE_TENANT_ID": "tenant",
        "AZURE_CLIENT_ID": "client",
        "AZURE_FEDERATED_TOKEN_FILE": str(proof),
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(azure_login, "_until", 0.0)
    seen = []

    def post(url, data, timeout):
        seen.append((url, data))
        return httpx.Response(200, json={"access_token": f"t{len(seen)}", "expires_in": 3600})

    monkeypatch.setattr(azure_login.httpx, "post", post)
    return proof, seen


def test_the_token_is_kept_until_shortly_before_its_end(entra, monkeypatch):
    proof, seen = entra
    assert azure_login.token() == azure_login.token() == "t1"
    assert seen[0][0] == "https://login.example/tenant/oauth2/v2.0/token"
    proof.write_text("proof-2")
    later = azure_login.time.time() + 3400
    monkeypatch.setattr(azure_login.time, "time", lambda: later)
    assert azure_login.token() == "t2"
    assert seen[1][1]["client_assertion"] == "proof-2"


def test_a_refusal_gives_the_reason_and_not_the_proof(entra, monkeypatch):
    no = httpx.Response(401, json={"error_description": "AADSTS700213: unknown pod"})
    monkeypatch.setattr(azure_login.httpx, "post", lambda *a, **k: no)
    with pytest.raises(RuntimeError, match="AADSTS700213") as e:
        azure_login.token()
    assert "proof" not in str(e.value)


def test_each_new_connection_gets_the_token(entra):
    params = {}
    azure_login.give_token(None, None, (), params)
    assert params == {"password": "t1"}


def test_keys_come_from_files(monkeypatch, tmp_path):
    f = tmp_path / "key"
    f.write_text("from-the-vault\n")
    monkeypatch.setenv("AEROTRACE_LLM_KEY", "")
    monkeypatch.setenv("AEROTRACE_LLM_KEY_FILE", str(f))
    monkeypatch.setenv("SOMETHING_KEY_FILE", str(tmp_path / "missing"))  # not ours: left alone
    read_key_files()
    assert os.environ["AEROTRACE_LLM_KEY"] == "from-the-vault"


def test_a_role_name_cannot_carry_sql():
    with pytest.raises(ValueError):
        rights.create_database('x"; drop table users; --')


@pytest.mark.skipif(not URL, reason="needs PostgreSQL")
def test_the_website_has_only_the_rights_it_needs(monkeypatch):
    role, base = "id-website-test", make_url(URL)
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    name = "aerotrace_rights_test"
    cfg = get_settings()

    def use(url):
        monkeypatch.setattr(cfg, "database_url", url.render_as_string(hide_password=False))
        get_engine.cache_clear()

    with admin.connect() as c:
        c.execute(text(f"drop database if exists {name}"))
        c.execute(text(f'drop role if exists "{role}"'))
        c.execute(text(f"create role \"{role}\" login password 'x'"))
    try:
        use(base.set(database=name))
        for _ in range(2):  # an update repeats it
            cli.main(["prepare-database", "--app-role", role])
        get_engine().dispose()
        use(base.set(database=name, username=role, password="x"))
        assert [done for _, done in rights.attempts()] == [False] * len(rights.FORBIDDEN)
        monkeypatch.setenv("LAB_ADMIN_PASSWORD", "cobalt-Rivet-9041x")
        for _ in range(2):  # its normal work goes on, and the second time changes nothing
            cli.main(["first-setup", "rights@example.org"])
        with get_engine().connect() as c:
            assert c.scalar(text("select count(*) from users")) == 1
        get_engine().dispose()
    finally:
        monkeypatch.undo()
        get_engine.cache_clear()
        with admin.connect() as c:
            c.execute(text(f"drop database if exists {name} with (force)"))
            c.execute(text(f'drop role if exists "{role}"'))
        admin.dispose()


@pytest.mark.skipif(not URL, reason="needs PostgreSQL")
def test_the_log_check_would_notice_an_administrator():
    assert any(done for _, done in rights.attempts())


def test_every_table_of_the_rules_exists():
    from aerotrace_lab.db import Base

    assert set(rights.APPEND_ONLY) <= set(Base.metadata.tables)
    named = {w for _, q in rights.FORBIDDEN for w in re.findall(r"documents|audit_events", q)}
    assert named <= set(Base.metadata.tables)
