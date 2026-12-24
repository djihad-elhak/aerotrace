"""The live system with any model, on the 149 questions of the final test. One model call per question
gives two results: the sentences as written (plain RAG), and after the checks (AeroTrace).

    python eval/run_offline.py            with the model of AEROTRACE_LLM_URL or models/llm

These questions were used to design the corrected version, so this compares models. It proves nothing
about new questions. A run that stops can be continued with the same command.
"""

import json
import re
import time
from pathlib import Path

import numpy as np

from aerotrace.config import Settings
from aerotrace.llm import from_env
from aerotrace.pipeline import Pipeline
from aerotrace.verify import normalize
from common import bootstrap

HERE = Path(__file__).parent


def main() -> None:
    llm = from_env(Settings().model_dir)
    if llm is None:
        raise SystemExit("No model: set AEROTRACE_LLM_URL and _MODEL, or put a file in models/llm")
    p = Pipeline(llm=llm)
    name = re.sub(r"[^A-Za-z0-9.-]", "-", llm.name)
    path = HERE / "results" / f"offline_{name}.json"
    rows = json.loads(path.read_text("utf-8"))["rows"] if path.exists() else []
    done = {r["id"] for r in rows}
    questions = [
        json.loads(x) for x in (HERE / "questions_v2.jsonl").read_text("utf-8").splitlines()
    ]
    out = {"model": llm.name, "rows": rows}
    for q in questions:
        if q["id"] in done:
            continue
        t = time.perf_counter()
        a = p.ask(q["question"])
        if a.model_unavailable:
            print(f"Stopped at {q['id']}: the model does not answer. Run again to continue.")
            break
        written = " ".join(c.text for c in [*a.claims, *a.rejected])
        kept = " ".join(c.text for c in a.claims)
        row = {
            "id": q["id"],
            "answerable": bool(q["gold"]),
            "seconds": round(time.perf_counter() - t, 1),
        }
        for system, text in (("plain", written), ("checked", kept)):
            right = bool(text) and all(re.search(f, normalize(text)) for f in q["facts"])
            row[system] = {
                "answered": bool(text),
                "correct": right if q["gold"] else None,
                "text": text,
            }
        rows.append(row)
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
        print(f"\r{len(rows)} of {len(questions)}", end="", flush=True)
    print()
    for system in ("plain", "checked"):
        good = [r[system]["correct"] for r in rows if r["answerable"]]
        false = [r[system]["answered"] for r in rows if not r["answerable"]]
        if good and false:
            out[system] = {"correct": bootstrap(good), "false_answers": bootstrap(false)}
            print(system, "correct {:.0%} [{:.0%}, {:.0%}]".format(*bootstrap(good)),
                  "false answers {:.0%} [{:.0%}, {:.0%}]".format(*bootstrap(false)))  # fmt: skip
    out["seconds_median"] = float(np.median([r["seconds"] for r in rows]))
    print("median seconds", out["seconds_median"])
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
