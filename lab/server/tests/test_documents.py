"""Private documents: who can read what, everywhere text could escape."""

import json
import random
import re

import pytest
from aerotrace.config import Settings as Core
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_assistant import read

from aerotrace_lab import library
from aerotrace_lab.assistant import Assistant
from aerotrace_lab.db import get_engine
from aerotrace_lab.models import Document, DocumentPassage, DocumentReader, Membership, User
from aerotrace_lab.settings import get_settings

pytestmark = pytest.mark.skipif(
    not (Core().model_dir / "reranker" / "model.onnx").exists(), reason="search models are missing"
)


def pdf(*pages: str) -> bytes:
    """A small valid PDF with one text line per line."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]  # fmt: skip
    kids = []
    for text in pages:
        lines = "".join(f"({x}) Tj 0 -14 Td " for x in text.splitlines())
        stream = f"BT /F1 11 Tf 50 780 Td {lines}ET"
        kids.append(f"{len(objects) + 1} 0 R")
        objects.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents "
                       f"{len(objects) + 2} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")  # fmt: skip
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>"
    out, places = b"%PDF-1.4\n", []
    for n, o in enumerate(objects, 1):
        places.append(len(out))
        out += f"{n} 0 obj\n{o}\nendobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{p:010d} 00000 n \n".encode() for p in places)
    return out + (f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
                  f"startxref\n{start}\n%%EOF").encode()  # fmt: skip


BRAKE = pdf(
    "1 Purpose\nThis specification covers the wheel brake system of the Heron demonstrator.",
    "2 Performance\nThe brake pressure shall reach 207 bar within 0.4 seconds after the pilot command.\n"
    "The codename of the brake supplier is Quillfeather.",
)
ASK = "What brake pressure shall be reached after the pilot command?"


class Model:
    """Repeats the first passage and keeps what it was sent."""

    name, url = "scripted", ""

    def __init__(self):
        self.sent = []

    def complete(self, messages, schema=None, max_tokens=256):
        self.sent.append(json.dumps(messages))
        if schema is None:
            return "x"
        if "question" in schema["properties"]:
            return json.dumps({"question": ASK})
        text = messages[1]["content"].split("[S1]")[1].split("\n")[1]
        claim = re.split(r"(?<=\.)\s", text)[0]  # only what it was given
        return json.dumps({"claims": [{"source": "S1", "text": claim}]})


@pytest.fixture(scope="module")
def built():
    return Assistant(Model())


@pytest.fixture
def ai(built, monkeypatch):
    built.llm.sent, built.llm.url = [], ""
    built.memory.clear()
    library.indexes.kept.clear()
    for where in ("routers.assistant", "routers.documents", "routers.trace", "main"):
        monkeypatch.setattr(f"aerotrace_lab.{where}.assistant", lambda: built)
    return built


def add(person, url, name="Brake specification.pdf", body=BRAKE):
    return person.call("POST", url + "/documents", content=body, headers={"x-document-name": name})


def ask(person, url, question=ASK, scope="documents", **kw):
    return person.call(
        "POST", url + "/assistant/ask", json={"question": question, "scope": scope} | kw
    )


def test_an_answer_cites_the_document_and_the_page(world, login, ai):
    bob, url = login("bob"), world["one"]
    d = add(bob, url)
    assert d.status_code == 201, d.text
    assert d.json()["name"] == "Brake specification" and d.json()["pages"] == 2
    a = dict(read(ask(bob, url)))["answer"]
    assert a["claims"][0]["citation"] == "Brake specification, p. 2"
    assert a["claims"][0]["document"] == {
        "id": d.json()["id"],
        "page": 2,
        "passage": d.json()["id"] + "#1",
    }
    both = dict(read(ask(bob, url, scope="both")))["searched"]
    assert both["private"] == 2 and both["searched"] > 2 and len(both["passages"]) == 5
    assert any(p["document"] is None for p in both["passages"])


def test_a_new_document_is_seen_by_nobody_else(world, login, ai):
    ada, bob, cy, eve = (login(n) for n in ("ada", "bob", "cy", "eve"))
    url = world["one"]
    d = add(bob, url, "Quillfeather.pdf").json()
    at = f"{url}/documents/{d['id']}"
    for other in (ada, cy):  # Ada owns the workspace, and that gives no right to read
        assert other.call("GET", url + "/documents").json()["documents"] == []
        assert other.call("GET", at).status_code == 404
        assert ask(other, url).status_code == 422
        assert other.call("PUT", at + "/access", json={"everyone": True}).status_code == 404
    assert cy.call("DELETE", at).status_code == 404
    assert eve.call("GET", f"{world['two']}/documents/{d['id']}").status_code == 404
    assert eve.call("DELETE", f"{world['two']}/documents/{d['id']}").status_code == 404
    # The owner sees that something exists, not what it is
    seen = ada.call("GET", url + "/documents/hidden").text + ada.call("GET", url + "/activity").text
    assert d["id"][:8] in seen and "Quillfeather" not in seen
    assert cy.call("GET", url + "/documents/hidden").status_code == 403


def test_a_document_stays_in_its_workspace(world, login, ai):
    """ "Everyone" means everyone in this workspace, and a reader keeps workspaces apart too."""
    bob, eve, one, two = login("bob"), login("eve"), world["one"], world["two"]
    at = f"/documents/{add(bob, one).json()['id']}"
    bob.call("PUT", one + at + "/access", json={"everyone": True})
    with Session(get_engine()) as db:  # Bob also joins the other workspace
        bob_id = db.scalar(select(User.id).where(User.email == bob.email))
        db.add(Membership(user_id=bob_id, workspace_id=two.split("/")[-1], role="viewer"))
        db.commit()
    for person in (eve, bob):
        assert person.call("GET", two + "/documents").json()["documents"] == []
        assert person.call("GET", two + at).status_code == 404
        assert ask(person, two).status_code == 422
    assert "207" in ask(bob, one).text


def test_sharing_and_taking_back(world, login, ai):
    ada, bob, cy, url = login("ada"), login("bob"), login("cy"), world["one"]
    at = f"{url}/documents/{add(bob, url).json()['id']}"
    ids = {m["name"]: m["user_id"] for m in bob.call("GET", url + "/members").json()["members"]}
    bob.call("PUT", at + "/access", json={"everyone": False, "readers": [ids["Cy"]]})
    assert "207" in ask(cy, url).text and ask(ada, url).status_code == 422
    assert "readers" not in cy.call("GET", at).json()  # who else reads it is not Cy's business
    assert cy.call("PUT", at + "/access", json={"everyone": True}).status_code == 403
    assert cy.call("DELETE", at).status_code == 403
    bob.call("PUT", at + "/access", json={"everyone": True})
    assert "207" in ask(ada, url).text
    # Taken back: refused at the next question, although an index was kept in memory
    bob.call("PUT", at + "/access", json={"everyone": False, "readers": []})
    assert library.indexes.kept
    assert ask(cy, url).status_code == ask(ada, url).status_code == 422
    assert "207" in ask(bob, url).text
    assert ada.call("DELETE", at).status_code == 204 and not library.indexes.kept
    assert ask(bob, url).status_code == 422


def test_only_members_can_be_readers(world, login, ai):
    bob, eve, url = login("bob"), login("eve"), world["one"]
    at = f"{url}/documents/{add(bob, url).json()['id']}"
    eve_id = eve.call("GET", "/api/auth/me").json()["user"]["id"]
    body = {"everyone": False, "readers": [eve_id]}
    assert bob.call("PUT", at + "/access", json=body).status_code == 422


def test_a_right_does_not_survive_removal_from_the_team(world, login, ai):
    ada, bob, cy, url = login("ada"), login("bob"), login("cy"), world["one"]
    at = f"{url}/documents/{add(bob, url).json()['id']}"
    members = {m["name"]: m for m in ada.call("GET", url + "/members").json()["members"]}
    readers = [members["Cy"]["user_id"]]
    bob.call("PUT", at + "/access", json={"everyone": False, "readers": readers})
    ada.call("DELETE", f"{url}/members/{members['Cy']['id']}")
    assert ask(cy, url).status_code == 404
    with Session(get_engine()) as db:  # Cy is invited again
        db.add(Membership(user_id=readers[0], workspace_id=url.split("/")[-1], role="viewer"))
        db.commit()
    assert cy.call("GET", at).status_code == 404 and ask(cy, url).status_code == 422


def test_answers_from_documents_are_not_remembered_for_others(world, login, ai):
    bob, cy, url = login("bob"), login("cy"), world["one"]
    add(bob, url)
    assert "207" in ask(bob, url).text and "207" in ask(bob, url, scope="both").text
    assert not ai.memory
    assert "207" not in ask(cy, url, scope="rules").text


def test_private_text_does_not_leave_the_network(world, login, ai, monkeypatch):
    bob, url = login("bob"), world["one"]
    add(bob, url)
    ai.llm.url = "https://api.groq.com/openai/v1"
    left = bob.call("GET", url + "/assistant").json()
    assert left["private_to_model"] is False
    history = [{"question": "Earlier?", "answer": "The pressure is 207 bar."}]
    events = dict(read(ask(bob, url, history=history, compare=True)))
    assert "not sent" in events["limit"] and events["answer"]["status"] == "extract"
    assert ai.llm.sent == []  # neither the passages, nor the question, nor the conversation
    assert bob.call("GET", url + "/assistant").json()["calls_left"] == left["calls_left"]
    monkeypatch.setattr(get_settings(), "private_to_outside_model", True)
    assert dict(read(ask(bob, url)))["answer"]["claims"] and ai.llm.sent


@pytest.mark.parametrize("url, inside", [
    ("", True), ("http://localhost:11434/v1", True), ("http://10.0.3.4/v1", True),
    ("http://llm:8000/v1", True), ("http://llm.models.svc.cluster.local/v1", True),
    ("https://api.groq.com/openai/v1", False), ("http://8.8.8.8/v1", False),
    ("http://localhost.evil.com/v1", False), ("http://10.0.3.4.evil.com/v1", False),
])  # fmt: skip
def test_which_models_are_inside(url, inside):
    assert library._inside(url) is inside


def test_bad_files(world, login, ai, monkeypatch):
    bob, cy, url = login("bob"), login("cy"), world["one"]
    assert add(cy, url).status_code == 403  # viewers read
    for body, words in ((b"MZ\x90 not a pdf", "not a PDF"), (b"%PDF-1.4 rubbish", "damaged"),
                        (pdf(""), "No text"), (b"", "empty")):  # fmt: skip
        r = add(bob, url, body=body)
        assert r.status_code == 422 and words in r.json()["detail"], r.text
    monkeypatch.setattr(get_settings(), "max_pages", 1)
    assert "limit is 1" in add(bob, url).json()["detail"]
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    assert add(bob, url).status_code == 413
    assert add(bob, url, name="%00.pdf").status_code == 422
    assert bob.call("GET", url + "/documents").json()["documents"] == []


def test_the_reader_process_gets_no_secret(monkeypatch):
    monkeypatch.setenv("AEROTRACE_LLM_KEY", "secret")
    seen = {}

    def run(*a, **kw):
        seen.update(kw["env"])
        raise library.subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(library.subprocess, "run", run)
    with pytest.raises(library.Unreadable, match="too long"):
        library.read_pdf(BRAKE)
    assert "secret" not in str(seen) and not [k for k in seen if "KEY" in k or "DATABASE" in k]


def test_random_rights_never_leak(world, login, ai):
    """30 documents, each with its own secret word, random rights, every person asks for each one."""
    rng = random.Random(7)
    url, space = world["one"], world["one"].split("/")[-1]
    encoder = ai.with_model.retriever.encoder
    secrets, allowed = {}, {}
    with Session(get_engine()) as db:
        ids = {n: db.scalar(select(User.id).where(User.email == f"{n}@example.org"))
               for n in ("ada", "bob", "cy")}  # fmt: skip
        for n in range(30):
            word = "zq" + "".join(rng.choices("bcdfghjklmnp", k=9))
            everyone, readers = rng.random() < 0.15, {p for p in ids if rng.random() < 0.35}
            d = Document(
                workspace_id=space,
                name=f"Report {n} {word}",
                pages=1,
                empty_pages=[],
                everyone=everyone,
            )
            db.add(d)
            db.flush()
            text = f"The access code of store {n} is {word}. The store keeps landing gear parts."
            for p in library.passages(encoder, d.name, [text]):
                p.document_id = d.id
                db.add(p)
            db.add_all(DocumentReader(document_id=d.id, user_id=ids[p]) for p in readers)
            secrets[n], allowed[n] = word, set(ids) if everyone else readers
        db.commit()
        assert db.query(DocumentPassage).count() == 30
    checked = found = right = 0
    for name in ids:
        person = login(name)
        listed = person.call("GET", url + "/documents").text
        for n, word in secrets.items():
            assert (word in listed) is (name in allowed[n])
            question = f"What is the access code of store {n}?"
            for scope in ("documents", "both") if n % 6 == 0 else ("documents",):
                told = ask(person, url, question, scope).text
                leaked = [k for k, w in secrets.items() if w in told and name not in allowed[k]]
                assert not leaked, f"{name} saw {leaked}"
                checked += 1
                right += name in allowed[n]
                found += word in told and name in allowed[n]
    # The test would also pass if the search found nothing, so check that it finds what is allowed
    assert checked == 105 and found == right > 20
    # Forbidden text does not reach the model either
    assert all(w not in " ".join(ai.llm.sent) for n, w in secrets.items() if not allowed[n])


def test_the_demo_shows_documents_but_takes_none(ai, monkeypatch):
    from aerotrace_lab.cli import load_demo
    from aerotrace_lab.main import create_app

    monkeypatch.setattr(get_settings(), "demo", True)
    load_demo()
    http = TestClient(create_app())
    me = http.post("/api/auth/demo").json()
    http.headers["x-csrf-token"] = me["csrf_token"]
    url = f"/api/workspaces/{me['workspaces'][0]['id']}"
    assert len(http.get(url + "/documents").json()["documents"]) == 2
    body = {"question": "How long shall the parking brake hold the Heron?", "scope": "documents"}
    told = dict(read(http.post(url + "/assistant/ask", json=body)))["answer"]
    assert told["passages"][0]["document"] and "8 hours" in told["passages"][0]["text"]
    r = http.post(url + "/documents", content=BRAKE)
    assert r.status_code == 403 and "read-only" in r.text
