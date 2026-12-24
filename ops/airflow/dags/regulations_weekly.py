"""Every Monday: fetch the regulations, see what changed, test the search, publish.

If nothing changed, the run stops after the comparison. If a check fails, the version in use stays.
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from airflow.sdk import dag, task

PROJECT = Path(os.environ.get("AEROTRACE_HOME", "/opt/aerotrace"))
STORE = Path(os.environ.get("AEROTRACE_STORE", "/var/lib/aerotrace"))
SOURCE = os.environ.get("AEROTRACE_SOURCE", "")


@dag(
    schedule="17 5 * * 1",
    start_date=datetime(2027, 1, 4),
    catchup=False,
    max_active_runs=1,  # two runs must never publish at the same time
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    tags=["aerotrace"],
    doc_md=__doc__,
)
def regulations_weekly():
    @task
    def fetch() -> str:
        from aerotrace import refresh

        return refresh.fetch(STORE, SOURCE or refresh.SOURCE)

    @task.short_circuit
    def something_new(version: str) -> bool:
        from aerotrace import refresh

        now = refresh.current(STORE)
        return now is None or now.name != version

    @task(retries=0)
    def compare(version: str) -> dict:
        from aerotrace import refresh
        from aerotrace.parsing import load_corpus

        now = refresh.current(STORE)
        new = load_corpus(STORE / "versions" / version)
        old = load_corpus(now) if now else {}
        if problems := refresh.check(old, new):
            raise ValueError("Not published: " + "; ".join(problems))
        report = refresh.compare(old, new) if old else {"added": [], "removed": [], "changed": []}
        print(json.dumps(report, indent=1))
        return report

    @task
    def index(version: str) -> int:
        from aerotrace import refresh

        return refresh.build_index(STORE / "versions" / version)

    @task(retries=0)
    def quality_gate(version: str) -> None:
        subprocess.run(
            [sys.executable, str(PROJECT / "eval" / "gate.py"), "--corpus", str(STORE / "versions" / version)],
            check=True,
        )  # fmt: skip

    @task
    def publish(version: str, report: dict) -> str:
        from aerotrace import refresh

        return str(refresh.publish(STORE, version, report))

    version = fetch()
    report = compare(version)
    (
        something_new(version)
        >> report
        >> index(version)
        >> quality_gate(version)
        >> publish(version, report)
    )


regulations_weekly()
