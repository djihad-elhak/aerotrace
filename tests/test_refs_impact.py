import pytest

from aerotrace.impact import (
    ImpactAnalyzer,
    Sheet,
    diff_sections,
    parse_citation,
    word_diff,
)  # fmt: skip
from aerotrace.parsing import Paragraph, Section
from aerotrace.refs import find_refs, mask_refs

KNOWN = {"25.119", "25.121", "25.331", "25.333", "25.335", "25.810"}


@pytest.mark.parametrize(
    "text, expected",
    [
        ("see § 25.121(a)(1).", [("25.121", ("a", "1"))]),
        ("§§ 25.119 and 25.121(d)", [("25.119", ()), ("25.121", ("d",))]),
        ("§§ 25.810(a)(1) and (d)", [("25.810", ("a", "1")), ("25.810", ("d",))]),
        ("§ 99.1 is unknown", []),
        ("a ratio of 25.121 without a section sign", []),
    ],
)
def test_find_refs(text, expected):
    assert find_refs(text, KNOWN) == expected


def test_range_reference_includes_sections_in_between():
    got = {s for s, _ in find_refs("§§ 25.331 through 25.335", KNOWN)}
    assert got == {"25.331", "25.333", "25.335"}


def test_mask_removes_the_number():
    assert "25.121" not in mask_refs("Comply with § 25.121(a) and § 25.119.")


def small_corpus():
    def sec(i, *paras):
        return Section(i, 25, f"Title {i}", "A", [Paragraph(p, t) for p, t in paras])

    return {
        s.id: s
        for s in (
            sec("25.1", (("a",), "Base rule on brakes."), (("b",), "Second rule.")),
            sec("25.2", (("a",), "Meet § 25.1(a).")),
            sec("25.3", (("a",), "Meet § 25.1(b).")),
            sec("25.4", (("c",), "Meet § 25.2.")),
            sec("25.5", (("a",), "Meet § 25.1.")),
        )
    }


def cites(rows):
    return [r["citation"] for r in rows]


def test_only_the_changed_paragraph_propagates():
    out = ImpactAnalyzer(small_corpus()).analyze("25.1(a)")
    assert cites(out["direct"]) == ["§ 25.2(a)", "§ 25.5(a)"]  # not 25.3, which cites (b)
    assert cites(out["transitive"]) == ["§ 25.4(c)"]


def test_test_sheets():
    sheets = [Sheet("T1", "", ("25.1(a)(1)",)), Sheet("T2", "", ("25.2",)),
              Sheet("T3", "", ("25.1(b)",))]  # fmt: skip
    out = ImpactAnalyzer(small_corpus()).analyze("25.1(a)", sheets)["test_sheets"]
    assert [(t["id"], t["impact"].split(":")[0]) for t in out] == [
        ("T1", "rerun"),
        ("T2", "review"),
    ]


def test_bad_citations():
    a = ImpactAnalyzer(small_corpus())
    with pytest.raises(ValueError):
        parse_citation("DO-178C")
    with pytest.raises(KeyError):
        a.analyze("25.99")
    with pytest.raises(KeyError):
        a.analyze("25.1(z)")


def test_diff_flags_numeric_changes():
    old = Section("25.1", 25, "", "", [Paragraph(("a",), "Withstand a 4-pound bird.")])
    new = Section("25.1", 25, "", "", [Paragraph(("a",), "Withstand an 8-pound bird."),
                                       Paragraph(("b",), "New text.")])  # fmt: skip
    first, second = diff_sections(old, new)
    assert (first.kind, first.numbers_changed, second.kind) == ("modified", True, "added")
    assert word_diff("a 4 b", "a 8 b") == "a [-4-] {+8+} b"


def test_real_graph(sections):
    out = ImpactAnalyzer(sections).analyze("25.1309(b)")
    assert "§ 25.901(c)" in cites(out["direct"])
    assert len(out["suggested"]) == 10
