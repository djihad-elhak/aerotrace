import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from aerotrace import api
from aerotrace.service import Service

pytestmark = pytest.mark.models


class NoLLM:
    name = "stub"

    def complete(self, messages, schema=None, max_tokens=256):
        return "{}"


@pytest.fixture(scope="module")
def service(has_models, tmp_path_factory):
    return Service(llm=NoLLM(), log_file=tmp_path_factory.mktemp("log") / "audit.jsonl")


@pytest.fixture(scope="module")
def client(service):
    api.state["service"] = service
    with TestClient(api.app) as c:
        yield c


def test_page_and_health(client):
    assert "AeroTrace" in client.get("/").text
    assert client.get("/health").json()["sections"] == 1369


def test_ask_writes_an_audit_record(client, service):
    r = client.post(
        "/ask",
        json={"question": "What colour must a cockpit voice recorder be on a transport airplane?"},
    )
    assert r.status_code == 200 and "orange" in r.json()["text"]
    last = json.loads(service.log_file.read_text("utf-8").splitlines()[-1])
    assert last["status"] == "extract" and last["model"] == "stub"


def test_impact(client):
    d = client.post("/impact", json={"citation": "25.1309(b)"}).json()
    assert d["direct"] and d["test_sheets"][0]["id"] == "DEMO-001"


@pytest.mark.parametrize("path, body, code", [
    ("/ask", {"question": ""}, 422),
    ("/ask", {"question": "     "}, 422),
    ("/impact", {"citation": "hello"}, 422),
    ("/impact", {"citation": "25.99999"}, 404),
])  # fmt: skip
def test_errors(client, path, body, code):
    assert client.post(path, json=body).status_code == code


def test_section(client):
    assert client.get("/section/25.1309").json()["title"].startswith("Equipment")
    assert client.get("/section/1.99").status_code == 404


def test_mcp_tools_are_exposed():
    mcp_server = pytest.importorskip("aerotrace.mcp_server")
    tools = asyncio.run(mcp_server.server.list_tools())
    assert {t.name for t in tools} == {"ask_regulation", "change_impact", "read_section"}
