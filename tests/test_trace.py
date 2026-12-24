"""Reading trace links from text: what counts as a link, and what must not."""

import pytest

from aerotrace.library import chunk, split_pages
from aerotrace.trace import build, refs, state


def read(*documents: str):
    chunks = []
    for d, text in enumerate(documents):
        parts = split_pages(text.split("\f"))
        chunks += [chunk(str(d), f"Doc {d}", i, *p) for i, p in enumerate(parts)]
    return build(chunks)


SPEC = """SYS-BRK-001. The brake shall stop the airplane. Component: BCU-20. Compliance: 14 CFR 25.735(b)(1), 25.1309(b).
SYS-BRK-002. The pressure shall reach 207 bar. Component: BCU-20.
SYS-BRK-003. The loss of braking shall be improbable."""


@pytest.mark.parametrize("text, want", [
    ("SRS 1-3", ["SRS 1", "SRS 2", "SRS 3"]),
    ("NFR 3, 6, 7", ["NFR 3", "NFR 6", "NFR 7"]),
    ("FR 5 and FR 6", ["FR 5", "FR 6"]),
    ("FR 24, NFR 14", ["FR 24", "NFR 14"]),
    ("SYS-009 to SYS-011", ["SYS-009", "SYS-010", "SYS-011"]),
    ("SYS-1 to SYS-99999", ["SYS-1", "SYS-99999"]),  # not a range: it would fill the memory
    ("SYS-BRK-002 and BCU-20", ["SYS-BRK-002", "BCU-20"]),
    ("In 2024 the A320 flew 3 to 5 times", []),
])  # fmt: skip
def test_identifiers_and_ranges(text, want):
    assert refs(text) == want


def test_a_chain_from_the_rule_to_the_anomaly():
    t = read(SPEC, "TST-1. A stop with one channel off. Verifies SYS-BRK-001. Result: 1.6 times. Passed.\n"
                   "TST-2. A pressure step. Verifies SYS-BRK-002. Result: 190 bar. Failed.\n"
                   "ANO-7. Opened by TST-2. The valve is slow. Status: open.")  # fmt: skip
    assert t.rules["SYS-BRK-001"] == ["25.735(b)(1)", "25.1309(b)"]
    assert t.linked("SYS-BRK-001", "component") == ["BCU-20"]
    assert t.linked("TST-2", "anomaly") == ["ANO-7"]
    assert [state(t, f"SYS-BRK-00{n}") for n in (1, 2, 3)] == ["verified", "failed", "untested"]
    assert t.items["TST-2"].name == "Doc 1" and t.items["TST-2"].page == 1


@pytest.mark.parametrize("words, result", [
    ("Result: 5 of 6. Failed.", "failed"),
    ("Result: passed with a delay of 0.2 seconds.", "passed"),
    ("Result: not passed.", "failed"),
    ("The test starts after a failed channel. Result: 3 bar. Passed.", "passed"),
    ("The pump passed fuel to the tank. Result: 3 bar.", "unclear"),  # never guess a success
    ("", "unclear"),
])  # fmt: skip
def test_results(words, result):
    t = read(SPEC, f"TST-1. A test. Verifies SYS-BRK-001. {words}")
    assert t.items["TST-1"].result == result


@pytest.mark.parametrize("words", [
    "Does not verify SYS-BRK-001.", "SYS-BRK-001 was not tested here.", "Uses unit BCU-20."])  # fmt: skip
def test_no_link_from_a_denial_or_a_part_that_a_test_uses(words):
    t = read(SPEC, f"TST-1. A test of the brakes. {words} Result: 3 bar. Passed.")
    assert not [x for x in t.links if "TST-1" in x]


def test_an_open_anomaly_hides_a_success():
    test = "TST-1. A test. Verifies SYS-BRK-001. Result: fine. Passed.\nANO-1. Found during TST-1. A noise. Status: "
    assert state(read(SPEC, test + "open."), "SYS-BRK-001") == "anomaly"
    assert state(read(SPEC, test + "closed."), "SYS-BRK-001") == "verified"
    assert state(read(SPEC, test + "to be seen."), "SYS-BRK-001") == "anomaly"


def test_statements_about_ranges_and_series_without_shall():
    t = read("FR 1 — One header shall be enough.\nFR 2 — The library shall be stable.\nFR 3 — Names shall be short.\n"
             "FR 4 — Iterators can use a pattern.",
             "SRS 1 — There shall be one entry.\nSRS 2 — It shall be a file.\nSRS 3 — It shall be small, see FR 3.\n"
             "SRS 1-3 >> satisfies FR 1\nSRS 9 >> satisfies FR 4")  # fmt: skip
    assert t.items["FR 4"].kind == "requirement"
    assert t.links == {("SRS 1", "FR 1"), ("SRS 2", "FR 1"), ("SRS 3", "FR 1")}  # "see" is no link


def test_problems_of_the_documents():
    t = read(SPEC, "SYS-BRK-002. The pressure shall reach 180 bar.\n"
                   "TST-1. A test. Verifies SYS-BRK-044. Result: ok. Passed.", SPEC)  # fmt: skip
    assert t.missing == [("TST-1", "SYS-BRK-044")]
    assert t.twice == [("SYS-BRK-002", "Doc 1", 1)]  # the third document repeats the same words


def test_a_long_requirement_over_two_passages_keeps_its_links():
    t = read(
        "SYS-1. The unit shall work. "
        + "It keeps working in the cold. " * 60
        + "Component: BCU-20."
    )
    assert t.linked("SYS-1", "component") == ["BCU-20"]
