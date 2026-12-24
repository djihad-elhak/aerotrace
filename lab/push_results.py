"""Send a results file to AeroTrace Lab. Standard library only, so it runs in any notebook.

export LAB_TOKEN=atl_...        # on Kaggle: Add-ons > Secrets, never in the notebook text
python push_results.py eval/results/answers_test_MODEL.json --to https://LAB/api/ingest/experiments/ID/results
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("file", type=Path)
    p.add_argument("--to", required=True, help="address shown on the experiment page")
    a = p.parse_args()
    token = os.environ.get("LAB_TOKEN")
    if not token:
        print("Set LAB_TOKEN first.", file=sys.stderr)
        return 2
    url = urlsplit(a.to)
    if url.scheme != "https" and url.hostname not in ("127.0.0.1", "localhost"):
        print(
            "Refused: the token would travel unencrypted. Use an https:// address.", file=sys.stderr
        )
        return 2
    req = urllib.request.Request(a.to, data=a.file.read_bytes(), method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})  # fmt: skip
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        print(f"Refused ({e.code}): {e.read().decode(errors='replace')[:500]}", file=sys.stderr)
        return 1
    print("Added:", ", ".join(out["imported"]))
    if out["still_awaiting"]:
        print("Still missing:", ", ".join(out["still_awaiting"]))
    if not out["model_matches"]:
        print("Careful: the file names another model:", out["model_in_file"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
