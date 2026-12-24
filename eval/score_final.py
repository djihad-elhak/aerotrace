"""The final test, scored again for the system that came out of it.

`final_test_Qwen3-8B.json` holds the official scores, computed on Kaggle by the frozen protocol.
This script adds one system that did not exist then: the prompt that allows the model to refuse,
followed by the claim checks. It uses the model outputs saved during the test, so no model runs.
That makes it a hint, not a proof: the idea came from these same questions.

    python eval/score_final.py
"""

import json
import re
from pathlib import Path

from aerotrace.config import Settings
from aerotrace.pipeline import Pipeline, judge, parse_claims
from aerotrace.verify import normalize

RESULTS = Path(__file__).parent / "results"
NAMES = {"plain_rag": "naive_rag", "rule_b": "aerotrace", "extractive": "extractive"}


def lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()]


def main() -> None:
    p = Pipeline(Settings())
    test = json.loads((RESULTS / "final_test_Qwen3-8B.json").read_text("utf-8"))
    raw = {r["id"]: r for r in lines(RESULTS / "final_outputs_Qwen3-8B.jsonl")}
    facts = {q["id"]: q["facts"] for q in lines(Path(__file__).parent / "questions_v2.jsonl")}
    out = {name: [] for name in (*NAMES.values(), "aerotrace-v2")}
    for r in test["rows"]:
        ms = 1000 * (r["retrieval_s"] + r["generation_s"])
        hits, claims, seen = p.retriever.search(r["question"], p.settings.top_k), [], set()
        for source, text in parse_claims(raw[r["id"]]["plain"]):
            n = int(source[1:]) - 1 if re.fullmatch(r"S\d+", source) else -1
            hit = hits[n] if 0 <= n < len(hits) else None
            if text.lower() in seen:
                continue
            seen.add(text.lower())
            c = judge(p.retriever, r["question"], text, hit, p.settings)
            claims.append(
                {"text": text, "citation": c.citation, "kept": c.supported, "reason": c.reason}
            )
        answer = " ".join(c["text"] for c in claims if c["kept"])
        good = bool(answer) and all(re.search(f, normalize(answer)) for f in facts[r["id"]])
        out["aerotrace-v2"].append({"question": r["id"], "answered": bool(answer), "answer": answer,
                                    "correct": good if r["gold"] else None, "claims": claims, "latency_ms": ms})  # fmt: skip
        for old, new in NAMES.items():
            s = r["systems"][old]
            shown = [
                {"text": c["text"], "citation": c["cite"], "kept": c["ok"], "reason": c["reason"]}
                for c in r["claims"]
            ]
            out[new].append({"question": r["id"], "answered": s["answered"], "answer": s["answer"] or "",
                             "correct": s["correct"] if r["gold"] else None, "claims": shown if new == "aerotrace" else [],
                             "latency_ms": 1000 * r["retrieval_s"] if new == "extractive" else ms})  # fmt: skip
    for name, items in out.items():
        yes, no = (
            [i for i in items if i["correct"] is not None],
            [i for i in items if i["correct"] is None],
        )
        print(
            f"{name:14} correct {sum(i['correct'] for i in yes)} of {len(yes)}, false answers {sum(i['answered'] for i in no)} of {len(no)}"
        )
    file = {"format": "aerotrace-results/1", "model": test["model"],
            "systems": [{"system": k, "items": v} for k, v in out.items()]}  # fmt: skip
    (RESULTS / "final_test_platform.json").write_text(
        json.dumps(file, ensure_ascii=False, indent=1), "utf-8"
    )


if __name__ == "__main__":
    main()
