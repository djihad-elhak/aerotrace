"""The live assistant: streaming, limits, roles, and approval of agent reports."""

import json

import pytest
from aerotrace.config import Settings as Core
from aerotrace.llm import Unavailable
from fastapi.testclient import TestClient

from aerotrace_lab.assistant import AGENT_CALLS, Assistant
from aerotrace_lab.main import create_app
from aerotrace_lab.settings import get_settings

BIRD = "What bird weight must the empennage of a transport airplane withstand?"
pytestmark = pytest.mark.skipif(
    not (Core().model_dir / "reranker" / "model.onnx").exists(), reason="search models are missing"
)


class Model:
    """Answers each kind of request in the right format."""

    name = "scripted"

    def __init__(self):
        self.calls, self.down = 0, False

    def complete(self, messages, schema=None, max_tokens=256):
        self.calls += 1
        if self.down:
            raise Unavailable("quota")
        if schema is None:
            return "Four pounds."
        keys = schema["properties"]
        if "tool" in keys:
            done = "Step 1" in messages[1]["content"]
            return json.dumps({"why": "x", "tool": "finish" if done else "read", "query": "",
                               "citation": "25.735(b)(1)", "other": ""})  # fmt: skip
        if "question" in keys:
            return json.dumps({"question": BIRD})
        if keys["claims"]["items"]["properties"]["source"]["enum"][0] == "E1":
            return json.dumps({"claims": [{"source": "E1", "text": "The airplane must be brought to rest within two times the stopping distance."}]})  # fmt: skip
        return json.dumps({"claims": [
            {"source": "S1", "text": "The empennage structure must assure continued safe flight after impact with an 8-pound bird."},
            {"source": "S1", "text": "The empennage structure must assure continued safe flight after impact with a 99-pound bird."},
        ]})  # fmt: skip


@pytest.fixture(scope="module")
def built():
    return Assistant(Model())


@pytest.fixture
def ai(built, monkeypatch):
    built.llm.down, built.llm.calls = False, 0
    built.memory.clear()
    for where in ("aerotrace_lab.routers.assistant", "aerotrace_lab.main"):
        monkeypatch.setattr(f"{where}.assistant", lambda: built)
    return built


def read(r):
    assert r.status_code == 200, r.text
    return [(e["event"], e["data"]) for e in map(json.loads, r.text.splitlines())]


def test_answer_with_every_step(world, login, ai):
    cy, url = login("cy"), world["one"] + "/assistant"
    events = read(cy.call("POST", url + "/ask", json={"question": BIRD, "compare": True}))
    assert [n for n, _ in events] == [
        "searched",
        "writing",
        "checked",
        "answer",
        "comparing",
        "others",
    ]
    e = dict(events)
    assert e["searched"]["passages"][0]["fused"]
    assert (
        e["answer"]["claims"][0]["citation"] == "§ 25.631"
        and "99" in e["answer"]["rejected"][0]["text"]
    )
    assert e["others"] == {"closed_book": "Four pounds.", "naive_rag": "Four pounds."}
    # The same question again costs nothing
    calls, left = ai.llm.calls, cy.call("GET", url).json()["calls_left"]
    again = read(cy.call("POST", url + "/ask", json={"question": BIRD, "compare": True}))
    assert dict(again) == {k: v for k, v in e.items() if k != "comparing"}
    assert ai.llm.calls == calls and cy.call("GET", url).json()["calls_left"] == left


def test_a_follow_up_uses_the_conversation(world, login, ai):
    body = {
        "question": "And the tail?",
        "history": [{"question": "Bird strike?", "answer": "4 pounds"}],
    }
    events = read(login("cy").call("POST", world["one"] + "/assistant/ask", json=body))
    assert events[0] == ("understood", {"question": BIRD})


def test_the_agent_knows_the_test_sheets(built):
    assert len(built.agent.sheets) == 12


def test_limits(world, login, ai, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_calls_per_person", AGENT_CALLS)
    cy, bob, url = login("cy"), login("bob"), world["one"] + "/assistant"
    read(cy.call("POST", url + "/ask", json={"question": BIRD}))
    r = cy.call("POST", url + "/agent", json={"task": "Check the brakes"})
    assert r.status_code == 429
    monkeypatch.setattr(get_settings(), "ai_calls_per_person", 1)
    events = dict(read(cy.call("POST", url + "/ask", json={"question": BIRD + " Again?"})))
    assert "limit" in events and events["answer"]["status"] == "extract"  # search still answers
    assert (
        bob.call("GET", url).json()["calls_left"] == 1
    )  # one person cannot use up another's share
    monkeypatch.setattr(get_settings(), "ai_calls_per_day", 1)
    assert bob.call("GET", url).json()["calls_left"] == 0


def test_model_out_of_order(world, login, ai):
    ai.llm.down = True
    cy, url = login("cy"), world["one"] + "/assistant"
    a = dict(read(cy.call("POST", url + "/ask", json={"question": BIRD})))["answer"]
    assert a["status"] == "extract" and a["model_unavailable"]
    assert not ai.memory
    events = read(cy.call("POST", url + "/agent", json={"task": "Check the brakes"}))
    assert events[-1][0] == "error"
    assert ai.slots._value == get_settings().ai_at_once  # nothing stays blocked


def test_too_many_people(world, login, ai):
    cy, url = login("cy"), world["one"] + "/assistant"
    held = [ai.slots] * get_settings().ai_at_once + [ai.queue] * 10
    for s in held:
        s.acquire()
    try:
        events = read(cy.call("POST", url + "/ask", json={"question": BIRD}))
        assert events[0][0] == "error" and "minute" in events[0][1]  # at once, without waiting
    finally:
        for s in held:
            s.release()


def test_bad_input(world, login, ai):
    cy, url = login("cy"), world["one"] + "/assistant"
    for body in (
        {"question": "  a "},
        {"question": "x" * 501},
        {"question": BIRD, "history": [{}] * 9},
    ):
        assert cy.call("POST", url + "/ask", json=body).status_code == 422


def test_a_person_approves_the_report(world, login, ai):
    ada, bob, cy, eve = (login(n) for n in ("ada", "bob", "cy", "eve"))
    url = world["one"] + "/assistant"
    events = read(bob.call("POST", url + "/agent", json={"task": "Check the brakes"}))
    assert [n for n, _ in events] == ["step", "done", "writing", "report"]
    rid = events[-1][1]["id"]
    assert bob.call("GET", url + "/reports").json() == []  # nothing is saved by itself
    assert ada.call("GET", f"{url}/reports/{rid}").status_code == 404  # a draft is private
    assert cy.call("POST", f"{url}/reports/{rid}/approve").status_code == 403
    assert eve.call("GET", f"{world['two']}/assistant/reports/{rid}").status_code == 404
    assert bob.call("POST", f"{url}/reports/{rid}/approve").json()["approved_by"] == "Bob"
    assert cy.call("GET", url + "/reports").json()[0]["task"] == "Check the brakes"
    assert cy.call("GET", f"{url}/reports/{rid}").json()["claims"]
    assert "report.approved" in ada.call("GET", world["one"] + "/activity").text
    assert cy.call("DELETE", f"{url}/reports/{rid}").status_code == 403
    assert ada.call("DELETE", f"{url}/reports/{rid}").status_code == 204


def test_without_the_search_models(world, login):
    cy, url = login("cy"), world["one"] + "/assistant"
    assert cy.call("GET", url).json()["available"] is False
    assert cy.call("POST", url + "/ask", json={"question": BIRD}).status_code == 503


def test_public_demo(ai, monkeypatch):
    from aerotrace_lab.cli import load_demo

    monkeypatch.setattr(get_settings(), "demo", True)
    load_demo()
    http = TestClient(create_app())
    me = http.post("/api/auth/demo").json()
    http.headers["x-csrf-token"] = me["csrf_token"]
    url = f"/api/workspaces/{me['workspaces'][0]['id']}/assistant"
    assert dict(read(http.post(url + "/ask", json={"question": BIRD})))["answer"]["claims"]
    report = dict(read(http.post(url + "/agent", json={"task": "Check the brakes"})))["report"]
    assert "id" not in report and report["markdown"].startswith("# Check the brakes")
    assert http.get(url + "/reports").json() == []
    assert http.post(url + "/reports/x/approve").status_code == 403
    assert (
        http.post(url + "/ask", json={"question": BIRD}, headers={"x-csrf-token": "no"}).status_code
        == 403
    )
    monkeypatch.setattr(get_settings(), "demo", False)
