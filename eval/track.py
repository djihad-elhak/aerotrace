"""Record evaluations in MLflow and decide which version may be used.

  python eval/track.py log FILE...     one MLflow run and one registered version per result file
  python eval/track.py promote         test the newest version against the champion
  mlflow ui --backend-store-uri sqlite:///mlflow.db

The store is mlflow.db in the project, or MLFLOW_TRACKING_URI.

Promotion rule: on the same questions, the candidate must give no more false answers than the
champion and at least as many correct ones, and be better on one of the two.
"""

import argparse
import contextlib
import hashlib
import json
import os
import sys
from pathlib import Path

os.environ.setdefault(
    "MLFLOW_DISABLE_TELEMETRY", "true"
)  # nothing about our tests leaves the machine

import mlflow  # noqa: E402
from mlflow import MlflowClient  # noqa: E402
from mlflow.exceptions import MlflowException  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NAME = "aerotrace"


def counts(d: dict, system: str) -> dict:
    """Same two numbers for both result formats (first test and final test)."""
    pos, neg = [r for r in d["rows"] if r["gold"]], [r for r in d["rows"] if not r["gold"]]
    return {
        "correct": sum(r["systems"][system]["correct"] for r in pos), "of": len(pos),
        "false_answers": sum(r["systems"][system]["answered"] for r in neg), "of_unanswerable": len(neg),
    }  # fmt: skip


def setup() -> MlflowClient:
    mlflow.set_tracking_uri(
        os.environ.get("MLFLOW_TRACKING_URI", f"sqlite:///{ROOT / 'mlflow.db'}")
    )
    if not mlflow.get_experiment_by_name(NAME):
        local = "MLFLOW_TRACKING_URI" not in os.environ
        mlflow.create_experiment(NAME, (ROOT / "mlartifacts").as_uri() if local else None)
    mlflow.set_experiment(NAME)
    return MlflowClient()


def log(path: Path) -> str:
    client, d = setup(), json.loads(path.read_text("utf-8"))
    questions = hashlib.sha256(json.dumps(sorted(r["question"] for r in d["rows"])).encode()).hexdigest()[:12]  # fmt: skip
    ours = "aerotrace" if "aerotrace" in d["systems"] else "rule_a"
    with mlflow.start_run(run_name=d["model"].split("/")[-1]) as run:
        mlflow.log_params({"model": d["model"], "questions": questions, "min_score": 0.25,
                           "min_support": 0.6, "top_k": 5, "system": ours})  # fmt: skip
        for system in d["systems"]:
            c = counts(d, system)
            mlflow.log_metrics({f"{system.replace('+', '_with_')}/{k}": v for k, v in c.items()})
        mlflow.log_artifact(str(path))
    with contextlib.suppress(MlflowException):  # it exists already
        client.create_registered_model(NAME)
    c = counts(d, ours)
    tags = {k: str(v) for k, v in c.items()} | {"questions": questions, "model": d["model"]}
    v = client.create_model_version(NAME, run.info.artifact_uri, run.info.run_id, tags=tags)
    print(f"version {v.version}: {d['model']}, {c['correct']}/{c['of']} correct, "
          f"{c['false_answers']}/{c['of_unanswerable']} false answers")  # fmt: skip
    return v.version


def reasons_against(new: dict, champion: dict) -> list[str]:
    if new["questions"] != champion["questions"]:
        return ["it was not tested on the same questions as the champion"]
    a, b = ({k: int(t[k]) for k in ("correct", "false_answers")} for t in (new, champion))
    out = []
    if a["false_answers"] > b["false_answers"]:
        out.append(f"more false answers ({a['false_answers']} against {b['false_answers']})")
    if a["correct"] < b["correct"]:
        out.append(f"fewer correct answers ({a['correct']} against {b['correct']})")
    if not out and a == b:
        out.append("it is not better")
    return out


def promote() -> int:
    client = setup()
    versions = client.search_model_versions(f"name='{NAME}'")
    if not versions:
        sys.exit("Log a result first.")
    new = max(versions, key=lambda v: int(v.version))
    try:
        champion = client.get_model_version_by_alias(NAME, "champion")
    except MlflowException:
        champion = None
    if champion and champion.version == new.version:
        print(f"Version {new.version} is already the champion.")
        return 0
    problems = reasons_against(new.tags, champion.tags) if champion else []
    client.set_model_version_tag(NAME, new.version, "decision", "; ".join(problems) or "promoted")
    if problems:
        print(
            f"Version {new.version} REFUSED: {'; '.join(problems)}. Champion stays version {champion.version}."
        )
        return 1
    client.set_registered_model_alias(NAME, "champion", new.version)
    print(f"Version {new.version} is the champion.")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("log").add_argument("files", nargs="+", type=Path)
    sub.add_parser("promote")
    a = p.parse_args()
    if a.cmd == "promote":
        raise SystemExit(promote())
    for f in a.files:
        log(f)
