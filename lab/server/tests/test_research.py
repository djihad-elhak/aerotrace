import json

import pytest
from fastapi.testclient import TestClient

from aerotrace_lab import stats
from aerotrace_lab.settings import SERVER_DIR

LINES = [
    {
        "id": "Q1",
        "question": "How heavy a bird must the tail withstand?",
        "gold": "25.631",
        "facts": ["8 pound"],
    },
    {
        "id": "Q2",
        "question": "What colour is the voice recorder?",
        "gold": "25.1457(g)",
        "facts": ["orange"],
    },
    {"id": "Q3", "question": "What is the capital of France?", "gold": None, "facts": []},
]


def jsonl(lines):
    return "\n".join(json.dumps(x) for x in lines)


def results(answers, system="rag"):
    items = [
        {"question": k, "answered": a is not None, "answer": a or ""} for k, a in answers.items()
    ]
    return {
        "format": "aerotrace-results/1",
        "model": "m",
        "systems": [{"system": system, "items": items}],
    }


GOOD = {"Q1": "An 8-pound bird.", "Q2": "It is blue.", "Q3": None}


@pytest.fixture
def lab(world, login):
    ada = login("ada")
    base = world["one"]
    set_id = ada.call(
        "POST", base + "/question-sets", json={"name": "S", "jsonl": jsonl(LINES)}
    ).json()["id"]

    def experiment(name="E", systems=("rag",)):
        r = ada.call("POST", base + "/experiments", json={
            "name": name, "question_set_id": set_id, "split": "test", "model": "m", "systems": list(systems)})  # fmt: skip
        assert r.status_code == 201, r.text
        return f"{base}/experiments/{r.json()['id']}"

    return ada, base, set_id, experiment


def upload(person, url, data):
    return person.call("POST", url + "/results", content=json.dumps(data))


@pytest.mark.parametrize("change, message", [
    ({"gold": "25.99999"}, "not in the indexed"),
    ({"facts": ["9 pound"]}, "is not in §"),
    ({"question": "Must it withstand an 8-pound bird?"}, "already given"),
    ({"facts": ["("]}, "not a valid pattern"),
    ({"facts": []}, "at least one key fact"),
])  # fmt: skip
def test_weak_questions_are_refused(world, login, change, message):
    r = login("ada").call(
        "POST",
        world["one"] + "/question-sets",
        json={"name": "S", "jsonl": jsonl([LINES[0] | change])},
    )
    assert r.status_code == 422 and message in r.json()["detail"]


def test_import_scores_answers_on_the_server(lab):
    ada, _, _, experiment = lab
    url = experiment()
    r = upload(ada, url, results(GOOD))
    assert r.status_code == 200, r.text
    m = ada.call("GET", url).json()["runs"][0]["metrics"]
    assert (m["correct"]["k"], m["correct"]["n"], m["false_answers"]["k"]) == (1, 2, 0)


def test_results_are_final_and_the_set_is_locked(lab):
    ada, base, set_id, experiment = lab
    url = experiment()
    upload(ada, url, results(GOOD))
    assert upload(ada, url, results(GOOD)).status_code == 409
    q = ada.call("GET", f"{base}/question-sets/{set_id}").json()["questions"][0]
    r = ada.call("DELETE", f"{base}/question-sets/{set_id}/questions/{q['id']}")
    assert r.status_code == 409
    assert (
        ada.call("PATCH", url, json={"hypothesis": "changed after seeing results"}).status_code
        == 409
    )


@pytest.mark.parametrize("data, message", [
    (results({"Q1": "x", "Q2": "x"}), "have no answer"),
    (results(GOOD | {"Q9": "x"}), "not in this experiment"),
    (results(GOOD, "other"), "no planned system"),
    ({"format": "x"}, "Unknown format"),
    ([], "one JSON object"),
    ({"rows": 1, "systems": 2}, "incomplete"),
])  # fmt: skip
def test_bad_files_change_nothing(lab, data, message):
    ada, _, _, experiment = lab
    url = experiment()
    r = upload(ada, url, data)
    assert r.status_code == 422 and message in r.json()["detail"]
    assert ada.call("GET", url).json()["runs"][0]["status"] == "awaiting"


def test_deeply_nested_json(lab):
    ada, _, _, experiment = lab
    r = ada.call("POST", experiment() + "/results", content=b"[" * 200_000)
    assert r.status_code == 422


def test_real_evaluation_file(world, login):
    ada = login("ada")
    root = SERVER_DIR.parents[1] / "eval"
    sid = ada.call("POST", world["one"] + "/question-sets",
                   json={"name": "S", "jsonl": (root / "questions.jsonl").read_text("utf-8")}).json()["id"]  # fmt: skip
    eid = ada.call("POST", world["one"] + "/experiments", json={
        "name": "E", "question_set_id": sid, "split": "test", "model": "Qwen3-0.6B-Q4_K_M", "systems": ["naive_rag", "aerotrace"]}).json()["id"]  # fmt: skip
    url = f"{world['one']}/experiments/{eid}"
    raw = next((root / "results").glob("answers_test_Qwen3-0.6B*.json")).read_bytes()
    r = ada.call("POST", url + "/results", content=raw)
    assert r.json()["model_matches"] and "closed_book" in r.json()["ignored"]
    runs = ada.call("GET", url).json()["runs"]
    assert {x["reported_model"] for x in runs} == {"Qwen3-0.6B-Q4_K_M"}
    assert [x["metrics"]["correct"]["k"] for x in runs] == [42, 44]
    c = ada.call("GET", f"{world['one']}/compare?run={runs[0]['id']}&run={runs[1]['id']}").json()
    d = c["differences"][1]
    assert d["correct"]["gained"] - d["correct"]["lost"] == 2 and d["refused"]["gained"] == 20


def test_pack_never_contains_the_answers(lab):
    ada, _, _, experiment = lab
    text = ada.call("GET", experiment() + "/pack").text
    assert "Q1" in text and "8 pound" not in text and "25.631" not in text


def test_notebook_upload_with_token(lab):
    ada, base, _, experiment = lab
    token = ada.call("POST", base + "/tokens", json={"name": "k"}).json()["token"]
    url = "/api/ingest/experiments/" + experiment().rsplit("/", 1)[1] + "/results"
    from aerotrace_lab.main import app

    r = TestClient(app).post(
        url, content=json.dumps(results(GOOD)), headers={"authorization": f"Bearer {token}"}
    )
    assert r.status_code == 200 and r.json()["still_awaiting"] == []


def test_blind_review(lab, login):
    ada, base, _, experiment = lab
    url = experiment()
    upload(ada, url, results(GOOD))
    run = ada.call("GET", url).json()["runs"][0]["id"]
    seen = 0
    while (n := ada.call("GET", f"{base}/runs/{run}/review").json())["item"]:
        assert set(n["item"]) == {"id", "question", "citation", "answer"}
        ada.call("PUT", f"{base}/items/{n['item']['id']}/review", json={"verdict": "correct"})
        seen += 1
    assert seen == 2
    assert ada.call("GET", f"{base}/runs/{run}").json()["agreement"]["same"] == 1
    assert login("cy").call("GET", f"{base}/runs/{run}/review").status_code == 403


def test_only_equal_questions_are_compared(lab):
    ada, base, _, experiment = lab
    other = ada.call(
        "POST", base + "/question-sets", json={"name": "T", "jsonl": jsonl(LINES)}
    ).json()["id"]
    eid = ada.call(
        "POST",
        base + "/experiments",
        json={
            "name": "F",
            "question_set_id": other,
            "split": "test",
            "model": "m",
            "systems": ["rag"],
        },
    ).json()["id"]
    urls = [experiment(), f"{base}/experiments/{eid}"]
    ids = []
    for u in urls:
        upload(ada, u, results(GOOD))
        ids.append(ada.call("GET", u).json()["runs"][0]["id"])
    assert ada.call("GET", f"{base}/compare?run={ids[0]}&run={ids[1]}").status_code == 422


def test_owner_can_delete_an_experiment_with_reviews(lab):
    ada, base, _, experiment = lab
    url = experiment()
    upload(ada, url, results(GOOD))
    run = ada.call("GET", url).json()["runs"][0]["id"]
    item = ada.call("GET", f"{base}/runs/{run}/review").json()["item"]["id"]
    ada.call("PUT", f"{base}/items/{item}/review", json={"verdict": "partial"})
    assert ada.call("DELETE", url).status_code == 204
    assert ada.call("GET", base + "/experiments").json() == []


def test_regulations(login, world):
    ada = login("ada")
    assert (
        ada.call("GET", "/api/regulations/search?q=bird%20strike%20empennage").json()[0]["section"]
        == "25.631"
    )
    assert "§ 25.901(c)" in ada.call("GET", "/api/regulations/sections/25.1309").json()["cited_by"]
    assert ada.call("GET", "/api/regulations/impact?citation=25.1309(b)").json()["direct"]
    assert ada.call("GET", "/api/regulations/impact?citation=hello").status_code == 422


def test_statistics():
    w = stats.wilson(0, 20)
    assert w["low"] == 0 and 0.15 < w["high"] < 0.17
    p = stats.paired([True, False, False, False], [True, True, True, True])
    assert (p["gained"], p["lost"], p["p_value"]) == (3, 0, 0.25)
    assert stats.kappa([(True, True), (False, False)]) == 1
