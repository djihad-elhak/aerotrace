import json

import pytest

from aerotrace.pipeline import Pipeline, parse_claims, schema_for

pytestmark = pytest.mark.models
QUESTION = "How heavy is the bird that the tail of a transport airplane must survive hitting?"


class FakeLLM:
    """Returns a fixed reply, so the safety logic is tested without a real model."""

    name = "fake"

    def __init__(self):
        self.reply, self.calls = "", 0

    def complete(self, messages, schema=None, max_tokens=256):
        self.calls += 1
        return self.reply


@pytest.fixture(scope="module")
def pipe(has_models):
    return Pipeline(llm=FakeLLM())


def claim(text, source="S1"):
    return json.dumps({"claims": [{"source": source, "text": text}]})


def test_wrong_number_never_reaches_the_user(pipe):
    pipe.llm.reply = claim("The empennage must withstand impact with a 4-pound bird.")
    a = pipe.ask(QUESTION)
    assert a.status == "extract" and not a.claims
    assert "4" in a.rejected[0].reason and "8-pound" in a.text


def test_supported_claim_is_cited(pipe):
    pipe.llm.reply = claim("The empennage must withstand impact with an 8-pound bird.")
    a = pipe.ask(QUESTION)
    assert a.status == "answered" and a.claims[0].citation == "§ 25.631"


def test_true_but_irrelevant_claim_is_removed(pipe):
    pipe.llm.reply = claim(
        "Use of data on airplanes having similar structural design is acceptable."
    )
    a = pipe.ask(QUESTION)
    assert a.status == "extract" and "does not answer" in a.rejected[0].reason


def test_out_of_scope_is_refused_whatever_the_model_says(pipe):
    a = pipe.ask("How do I bake sourdough bread?")
    assert a.status == "refused" and not a.claims


@pytest.mark.parametrize(
    "reply", ["", "not json", '{"claims": "x"}', '{"claims": [{"text": "a"}]}', "[]"]
)
def test_malformed_model_output_falls_back_to_the_text(pipe, reply):
    pipe.llm.reply = reply
    assert pipe.ask(QUESTION).status == "extract"


def test_product_routing(pipe):
    hits = pipe.retriever.search("What does a system safety analysis require on a helicopter?")
    assert {h.chunk.part for h in hits} <= {27, 29}


def test_abbreviation_expansion(pipe):
    assert "supplemental type certificate" in pipe.retriever.expand("holding an STC")
    assert "one engine inoperative" in pipe.retriever.expand("OEI climb")


def test_empty_question(pipe):
    with pytest.raises(ValueError):
        pipe.ask("   ")


def test_parse_claims_ignores_reasoning():
    assert parse_claims("<think>hmm {}</think>" + claim("Text")) == [("S1", "Text")]


def test_schema_limits_sources():
    items = schema_for(2)["properties"]["claims"]["items"]
    assert items["properties"]["source"]["enum"] == ["S1", "S2"]
