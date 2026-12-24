import pytest

from aerotrace.verify import check_claim, finish, normalize, numbers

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
        ("The structure must withstand an 8-pound bird at", False, "incomplete"),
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


def test_a_copied_sentence_that_stops_is_finished_from_its_source():
    """Seen on the live site: the model stopped at "V C", the first example that visitors click."""
    source = ("(a) An intro. The structure must assure continued safe flight after impact with a bird when the velocity "
              "(along the flight path) is equal to V C at sea level, selected under § 25.335(a). Compliance is shown by test.")  # fmt: skip
    cut = "The structure must assure continued safe flight after impact with a bird when the velocity (along the flight path)is"
    done = finish(cut, source)
    assert done.startswith("The structure") and done.endswith("selected under § 25.335(a).")
    assert check_claim(done, source, 0.6).supported
    own_words = "A bird strike must not stop the airplane from landing safely when it is"
    assert finish(own_words, source) == own_words  # nothing is added to the model's own words
    assert not check_claim(own_words, source, 0.1).supported
    whole = "The structure must assure continued safe flight after impact with a bird."
    assert finish(whole, source) == whole
