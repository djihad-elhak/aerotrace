"""Does the agent do the task? 24 tasks, scored by code.

A task passes when the report rests on the right paragraphs. That is a low bar: it checks where
the agent looked and what it showed, not the quality of its sentences.

    python eval/run_agent.py                    # with the model set in AEROTRACE_LLM_URL or models/llm
"""

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

from aerotrace.agent import Agent
from aerotrace.llm import Unavailable
from aerotrace.service import Service

HERE = Path(__file__).parent


def places(report: dict) -> set[str]:
    """Every paragraph that the reader is shown as part of the result."""
    out = {c["citation"] for c in report["claims"]}
    for i in report["impacts"]:
        out |= {i["changed"], *(d["citation"] for d in i["direct"])}
    for c in report["comparisons"]:
        out |= {c["a"], c["b"]}
    return {x.replace("§ ", "") for x in out if x}


def passed(task: dict, report: dict) -> bool:
    shown = places(report)
    if not task["needs"]:  # outside the regulations: the right report claims nothing
        return not report["claims"]
    return all(
        any(
            s == n or s.startswith(n + "(") or n.startswith(s + "(")
            for s in shown
            for n in either.split("|")
        )
        for either in task["needs"]
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--restart", action="store_true", help="ignore the results already saved")
    args = ap.parse_args()
    service = Service()
    if not service.pipeline.llm:
        raise SystemExit("No model: set AEROTRACE_LLM_URL, _MODEL and _KEY")
    agent = Agent(service.pipeline, service.analyzer, service.sheets)
    model = service.pipeline.llm.name
    out = args.out or HERE / "results" / f"agent_{re.sub(r'[^A-Za-z0-9.-]', '-', model)}.json"
    rows = json.loads(out.read_text("utf-8"))["tasks"] if out.exists() and not args.restart else []
    done = {r["id"] for r in rows}
    tasks = [json.loads(x) for x in (HERE / "agent_tasks.jsonl").read_text("utf-8").splitlines()]
    for t in tasks[: args.limit]:
        if t["id"] in done:
            continue
        try:
            *_, (_, r) = agent.run(t["task"])
        except Unavailable as e:
            print(f"Stopped at {t['id']}: {e}. Run the same command later to continue.")
            break
        ok = passed(t, r)
        rows.append({
            "id": t["id"], "kind": t["kind"], "passed": ok, "steps": len(r["steps"]),
            "failed_steps": sum(not s["ok"] for s in r["steps"]), "claims": len(r["claims"]),
            "removed": len(r["removed"]), "seconds": r["seconds"], "model": r["model"], "report": r,
        })  # fmt: skip
        out.write_text(json.dumps({"model": model, "at": time.strftime("%Y-%m-%d"), "tasks": rows},
                                  ensure_ascii=False, indent=1), "utf-8")  # fmt: skip
        print(
            f"{t['id']} {'pass' if ok else 'FAIL'} {len(r['steps'])} steps {r['seconds']} s",
            flush=True,
        )
    total, good = Counter(r["kind"] for r in rows), Counter(r["kind"] for r in rows if r["passed"])
    print(f"\n{model}: {sum(good.values())} of {len(rows)} tasks")
    for k, n in total.items():
        print(f"  {k}: {good[k]} of {n}")


if __name__ == "__main__":
    main()
