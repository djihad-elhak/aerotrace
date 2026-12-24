"""The agent with a scripted model: what matters here is what the code allows, not the wording."""

import json

import httpx
import pytest

from aerotrace.agent import MAX_STEPS, Agent, cut, markdown
from aerotrace.impact import ImpactAnalyzer
from aerotrace.llm import Fallback, OpenAICompatible, Unavailable
from aerotrace.pipeline import Pipeline

pytestmark = pytest.mark.models


class Script:
    name = "script"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def complete(self, messages, schema=None, max_tokens=256):
        self.seen.append(messages)
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return r if isinstance(r, str) else json.dumps(r)


def do(tool, query="", citation="", other="", why="Because."):
    return {"why": why, "tool": tool, "query": query, "citation": citation, "other": other}


def claims(*pairs):
    return {"claims": [{"source": s, "text": t} for s, t in pairs]}


@pytest.fixture(scope="module")
def pipeline(has_models):
    return Pipeline()


@pytest.fixture(scope="module")
def analyzer(pipeline):
    return ImpactAnalyzer(pipeline.sections)


@pytest.fixture
def run(pipeline, analyzer):
    def go(task, *replies):
        pipeline.llm = Script(*replies)
        events = list(Agent(pipeline, analyzer).run(task))
        assert events[-1][0] == "report"
        return events, events[-1][1], pipeline.llm

    yield go
    pipeline.llm = None


def test_compares_and_reports_only_what_the_text_supports(run):
    events, r, llm = run(
        "Compare 25.735(b)(1) with 25.1309(c)",
        do("compare", citation="25.735(b)(1)", other="§ 25.1309(c)"),
        do("finish"),
        claims(
            ("E1", "The airplane must be brought to rest within two times the stopping distance."),
            ("E1", "The airplane must be brought to rest within five times the stopping distance."),
        ),
    )
    assert [c["text"].split("within ")[1][:3] for c in r["claims"]] == ["two"]
    assert "five" in r["removed"][0]["text"]
    assert r["comparisons"][0]["a"] == "§ 25.735(b)(1)"
    assert "Citations in the task: § 25.735(b)(1), § 25.1309(c)" in llm.seen[0][1]["content"]
    assert [n for n, _ in events] == ["step", "done", "writing", "report"]
    assert "two times" in markdown(r) and "five times" not in markdown(r)


def test_the_list_of_affected_paragraphs_comes_from_the_graph(run, analyzer):
    _, r, _ = run(
        "If § 25.1309(b) changes?", do("impact", citation="25.1309(b)"), do("finish"), claims()
    )
    assert r["impacts"][0]["direct"] == analyzer.analyze("25.1309(b)")["direct"]
    assert not r["note"]


@pytest.mark.parametrize("other", ["25.1431(a)", "25.1309(c)"])
def test_a_change_task_gets_every_text_at_once(run, other):
    """Seen with real models: they compared the changed paragraph with each one that cites it, or
    with its neighbours."""
    events, r, llm = run(
        "If 25.1309(b) changes, what else must I check?",
        do("impact", citation="25.1309(b)"),
        do("compare", citation="25.1309(b)", other=other),
        claims(("E1", "Each catastrophic failure condition must be extremely improbable.")),
    )
    assert [s["tool"] for s in r["steps"]] == ["impact"] and not r["comparisons"]
    assert "coffee makers" in llm.seen[-1][1]["content"]  # 25.1365(a), the seventh on the list
    assert "already in the report" in llm.seen[-1][0]["content"]


def test_a_comparison_that_was_asked_for_is_made(run):
    _, r, _ = run(
        "What changes for 25.1431(a) if 25.1309(b) changes? Compare them.",
        do("impact", citation="25.1309(b)"),
        do("compare", citation="25.1309(b)", other="25.1431(a)"),
        do("finish"),
        claims(),
    )
    assert len(r["comparisons"]) == 1


def test_a_stuck_model_is_moved_on(run):
    _, r, _ = run("Bird strike on a transport airplane", do("read", citation="99.1"))
    assert [s["tool"] for s in r["steps"]] == ["read", "search"]
    assert not r["steps"][0]["ok"] and r["steps"][1]["ok"]


def test_the_number_of_steps_is_limited(run):
    ids = ["25.571", "25.572", "25.581", "25.601", "25.603", "25.605", "25.607", "25.609", "25.611"]
    _, r, llm = run("Read many", *(do("read", citation=i) for i in ids))
    assert len(r["steps"]) == MAX_STEPS


def test_it_never_reports_before_looking(run):
    _, r, _ = run("Bird strike on a transport airplane", do("finish"), do("finish"), claims())
    assert r["steps"][0]["tool"] == "search"


def test_removed_claims_get_one_second_chance(run):
    wrong = claims(("E1", "The airplane must stop within ninety metres of the runway end."))
    right = claims(
        ("E1", "The airplane must be brought to rest within two times the stopping distance.")
    )
    _, r, llm = run("Brakes", do("read", citation="25.735(b)(1)"), do("finish"), wrong, right)
    assert len(r["claims"]) == 1 and len(llm.seen) == 4
    assert "ninety metres" in llm.seen[-1][1]["content"]
    _, r, llm = run("Brakes", do("read", citation="25.735(b)(1)"), do("finish"), wrong)
    assert not r["claims"] and r["note"] and len(llm.seen) == 4  # and then it stops


def test_a_source_that_was_not_opened_is_refused(run):
    _, r, _ = run("Brakes", do("read", citation="25.735(b)(1)"), do("finish"),
                  claims(("E7", "The airplane must be brought to rest.")))  # fmt: skip
    assert not r["claims"] and r["removed"][0]["citation"] is None


def test_unreadable_output_is_survived(run):
    _, r, _ = run("Bird strike on a transport airplane", "not JSON at all")
    assert r["steps"][0]["tool"] == "search" and not r["claims"]


def test_steps_of_an_answer_and_a_failing_model(pipeline):
    class Down:
        name = "down"

        def complete(self, *a, **k):
            raise Unavailable("quota")

    pipeline.llm = Down()
    q = "What bird weight must a transport airplane withstand?"
    events = dict(pipeline.steps(q))
    a = events["answer"]
    assert a.status == "extract" and a.model_unavailable and a.model is None
    s = events["searched"]
    assert s["relevant"] and set(s["parts"]) == {25, 26} and s["searched"] < s["of"]
    assert all(p["fused"] and (p["words"] or p["meaning"]) for p in s["passages"])
    assert (
        pipeline.standalone("And for helicopters?", [{"question": q, "answer": "4 pounds"}])
        == "And for helicopters?"
    )
    pipeline.llm = Script({"question": "What bird weight must a helicopter withstand?"})
    assert "helicopter" in pipeline.standalone(
        "And for helicopters?", [{"question": q, "answer": "x"}]
    )
    pipeline.llm = None


def test_model_servers(monkeypatch):
    calls = []

    def server(codes):
        codes = iter(codes)

        def handle(request):
            body = json.loads(request.content)
            calls.append(body.get("response_format", {}).get("type"))
            code = next(codes)
            headers = {"retry-after": "0"} if code == 429 else {}
            return httpx.Response(
                code, headers=headers, json={"choices": [{"message": {"content": "ok"}}]}
            )

        m = OpenAICompatible("https://llm.example/v1", "m", "k")
        m.client = httpx.Client(transport=httpx.MockTransport(handle))
        return m

    monkeypatch.setattr("time.sleep", lambda s: None)
    ask, schema = (
        [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
        {"type": "object"},
    )
    assert server([400, 200]).complete(ask, schema) == "ok"
    assert calls == ["json_schema", "json_object"]
    calls.clear()
    picky = server([400, 400, 200, 200])
    assert picky.complete(ask, schema) == "ok" and picky.complete(ask, schema) == "ok"
    assert calls == ["json_schema", "json_object", None, None]  # it remembers what works
    assert server([429, 200]).complete(ask) == "ok"  # waits, then succeeds
    first, second = server([503]), server([200, 200])
    both = Fallback([first, second])
    second.name = "second"
    assert both.complete(ask) == "ok" and both.name == "second"
    assert both.complete(ask) == "ok"  # the first one is resting, so it is not called again
    with pytest.raises(Unavailable) as e:
        server([401]).complete(ask)
    assert "k" not in str(e.value).split(":")[1]


def test_long_texts_are_cut_quickly_and_keep_their_lines():
    text = "(a) one two\n(b) three"
    assert cut(text, 260) == text  # an earlier version needed minutes for this
    assert cut(text, 4) == "(a) one two\n(b) ..."
    assert cut(text, 5) == text
