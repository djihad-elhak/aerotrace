import pytest

from aerotrace.verify import check_claim, normalize, numbers

SOURCE = (
    "(b)(1) The structure must withstand an 8-pound bird at sea level. "
    "(2) The load factor must not exceed 2,000 cycles or one-half of the limit."
)


@pytest.mark.parametrize(
    "claim, ok, reason",
    [
        ("The structure must withstand an 8-pound bird.", True, "supported"),
        ("The structure must withstand an eight pound bird.", True, "supported"),
        ("The structure must withstand a 4-pound bird.", False, "number not in source: 4"),
        ("The load factor must not exceed 2000 cycles.", True, "supported"),
        ("Flight attendants rest during the cruise phase.", False, "terms"),
        ("", False, "empty"),
        ("The structure must withstand—", False, "incomplete"),
        ("S1 § 25.631 Bird strike", False, "incomplete"),
    ],
)
def test_check_claim(claim, ok, reason):
    v = check_claim(claim, SOURCE, 0.6)
    assert v.supported is ok and reason in v.reason


def test_unknown_source_is_rejected():
    assert not check_claim("Anything", None, 0.6).supported


def test_added_negation_is_rejected():
    v = check_claim("The door may not open.", "The door may open.", 0.6)
    assert not v.supported and "negation" in v.reason


def test_labels_and_citations_are_not_values():
    assert numbers("(a)(2) As required by § 25.571(b), use 15 psi.") == {"15"}


def test_normalize():
    assert normalize("Twenty-five  thousand 25,000") == normalize("twenty five thousand 25000")
