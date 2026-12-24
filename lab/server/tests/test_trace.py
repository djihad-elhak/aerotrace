"""Traceability on the website: rights, decisions, suggestions."""

import pytest
from test_documents import add, ai, built, pdf  # noqa: F401

pytestmark = pytest.importorskip("test_documents").pytestmark

SPEC = pdf(
    "SYS-BRK-001. The parking brake shall hold the airplane for 8 hours.\\n"
    "Component: PBV-40. Compliance: 14 CFR 25.735\\(d\\).\\n"
    "SYS-BRK-002. The flight deck shall show a caution when the pressure is low.\\n"
    "Component: ACC-30. Compliance: 14 CFR 25.9999.".replace("\\n", "\n")
)
TESTS = pdf(
    "TST-101. Parking brake on a level runway. Verifies SYS-BRK-001. Result: 8 hours. Passed.\n"
    "TST-102. Low pressure caution on the flight deck simulator. Result: shown. Passed.\n"
    "TST-103. Tire wear. Verifies SYS-SECRET-009. Result: small. Passed."
)


def share(person, url, d, everyone=True):
    r = person.call("PUT", f"{url}/documents/{d['id']}/access", json={"everyone": everyone})
    assert r.status_code == 200


def test_the_chain_the_gaps_and_a_decision(world, login, ai):  # noqa: F811
    ada, bob, cy, url = login("ada"), login("bob"), login("cy"), world["one"]
    spec, report = add(bob, url, "Spec", SPEC).json(), add(bob, url, "Report", TESTS).json()
    t = bob.call("GET", url + "/trace").json()
    assert t["states"] == {"SYS-BRK-001": "verified", "SYS-BRK-002": "untested"}
    assert t["rules"]["SYS-BRK-001"] == ["25.735(d)"]
    assert t["gaps"]["unknown_rules"] == ["25.9999"]
    assert t["gaps"]["missing"] == [{"item": "TST-103", "identifier": "SYS-SECRET-009"}]
    assert t["gaps"]["orphan_tests"] == ["TST-102"]  # TST-103 names one, which is missing
    near = bob.call("GET", url + "/trace/suggestions").json()
    assert near[0] == {"test": "TST-102", "requirements": ["SYS-BRK-002", "SYS-BRK-001"]}

    where, link = url + "/trace/decisions", {"test": "TST-102", "requirement": "SYS-BRK-002"}
    for d in (spec, report):
        share(bob, url, d)
    assert cy.call("POST", where, json=link | {"confirmed": True}).status_code == 403
    assert ada.call("POST", where, json=link | {"confirmed": True}).status_code == 200
    t = cy.call("GET", url + "/trace").json()
    assert t["states"]["SYS-BRK-002"] == "verified" and t["confirmed"][0]["by"] == "Ada"
    # Rejected: not proposed again, for anyone. Taken back: proposed again
    ada.call("POST", where, json=link | {"confirmed": False})
    assert bob.call("GET", url + "/trace").json()["states"]["SYS-BRK-002"] == "untested"
    near = bob.call("GET", url + "/trace/suggestions").json()
    assert near[0]["requirements"] == ["SYS-BRK-001"]
    bob.call("POST", where, json=link | {"confirmed": None})
    assert bob.call("GET", url + "/trace/suggestions").json()[0]["requirements"][0] == "SYS-BRK-002"
    # A link that the document states cannot be denied here: the document must change
    written = {"test": "TST-101", "requirement": "SYS-BRK-001", "confirmed": False}
    assert bob.call("POST", where, json=written).status_code == 409
    wrong = {"test": "SYS-BRK-001", "requirement": "TST-101", "confirmed": True}
    assert bob.call("POST", where, json=wrong).status_code == 404


def test_each_person_sees_the_chain_of_their_own_documents(world, login, ai):  # noqa: F811
    ada, bob, cy, eve = (login(n) for n in ("ada", "bob", "cy", "eve"))
    url = world["one"]
    add(bob, url, "Spec", SPEC)
    report = add(bob, url, "Report", TESTS).json()
    link = {"test": "TST-102", "requirement": "SYS-BRK-002", "confirmed": True}
    assert bob.call("POST", url + "/trace/decisions", json=link).status_code == 200
    share(bob, url, report)  # the report only, not the specification
    for person in (ada, cy):
        got = person.call("GET", url + "/trace")
        t = got.json()
        assert {i["kind"] for i in t["items"]} == {"test"} and not t["links"] and not t["confirmed"]
        assert "SYS-BRK-002" not in got.text and "PBV-40" not in got.text
        assert person.call("GET", url + "/trace/suggestions").json() == []
    assert ada.call("POST", url + "/trace/decisions", json=link).status_code == 404
    assert "BRK-002" not in ada.call("GET", url + "/activity").text
    assert eve.call("GET", url + "/trace").status_code == 404
    assert eve.call("GET", world["two"] + "/trace").json()["items"] == []


def test_a_decision_is_hidden_when_the_test_is(world, login, ai):  # noqa: F811
    """The other half: the specification is shared, the report is not."""
    bob, cy, url = login("bob"), login("cy"), world["one"]
    spec = add(bob, url, "Spec", SPEC).json()
    add(bob, url, "Report", TESTS)
    link = {"test": "TST-102", "requirement": "SYS-BRK-002", "confirmed": True}
    bob.call("POST", url + "/trace/decisions", json=link)
    share(bob, url, spec)
    got = cy.call("GET", url + "/trace")
    assert got.json()["states"]["SYS-BRK-002"] == "untested" and got.json()["confirmed"] == []
    assert "TST-" not in got.text
    assert bob.call("GET", url + "/trace").json()["states"]["SYS-BRK-002"] == "verified"


def test_a_decision_leaves_with_its_document(world, login, ai):  # noqa: F811
    bob, url = login("bob"), world["one"]
    add(bob, url, "Spec", SPEC)
    report = add(bob, url, "Report", TESTS).json()
    link = {"test": "TST-102", "requirement": "SYS-BRK-002", "confirmed": True}
    bob.call("POST", url + "/trace/decisions", json=link)
    assert bob.call("DELETE", f"{url}/documents/{report['id']}").status_code == 204
    add(bob, url, "Report", TESTS)
    assert bob.call("GET", url + "/trace").json()["confirmed"] == []
