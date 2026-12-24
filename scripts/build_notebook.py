"""Write notebooks/aerotrace_kaggle.ipynb: the whole method in readable cells, for GPU T4 x2.

The parsing, BM25 and claim-check code is copied from src/aerotrace, so the notebook and the
package cannot drift apart. The regulations are downloaded from their public repository.
"""

import ast
import json
from pathlib import Path

from aerotrace.index import STOP

ROOT = Path(__file__).resolve().parents[1]
CORPUS_REPO = "https://github.com/xerj-org/corpus-ecfr-title-14"
CORPUS_COMMIT = "0520b312d9645977144dfd356caa3f37f323d017"


def take(module: str, *names: str) -> str:
    """Source of the named functions, classes and constants of one module, in the given order."""
    text = (ROOT / "src" / "aerotrace" / f"{module}.py").read_text("utf-8")
    lines, found = text.splitlines(), {}
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            found[node.name] = (start, node.end_lineno, True)
        elif isinstance(node, ast.AnnAssign):
            found[node.target.id] = (node.lineno, node.end_lineno, False)
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            found[node.targets[0].id] = (node.lineno, node.end_lineno, False)
    out = ""
    for name in names:
        start, end, is_block = found[name]
        source = "\n".join(lines[start - 1 : end]).replace("  # fmt: skip", "")
        out += ("\n\n" if is_block and out else "\n") + source
    return out.strip("\n")


def questions() -> str:
    rows = [
        json.loads(x) for x in (ROOT / "eval/questions_v2.jsonl").read_text("utf-8").splitlines()
    ]
    out = []
    for r in rows:
        out.append(f"    ({r['id']!r}, {r['question']!r}, {r['gold']!r}, {r['facts']!r}),")
    return "\n".join(out)


def cells() -> list[tuple[str, str]]:
    stop = sorted(STOP)
    stop_lines = [" ".join(stop[i : i + 16]) for i in range(0, len(stop), 16)]
    template = (ROOT / "scripts" / "notebook_template.md").read_text("utf-8")
    fill = {
        "REPO": CORPUS_REPO,
        "COMMIT": CORPUS_COMMIT,
        "PARSE": take("parsing", "LABEL", "ROMAN", "Paragraph", "_leading_labels", "_levels"),
        "SPLIT": take("parsing", "Chunk", "_words", "_common", "_split", "chunk_section"),
        "STOP": "\n        ".join(stop_lines),
        "BM25": take("index", "stem", "tokenize", "BM25"),
        "PARTS": take("config", "PART_NAMES"),
        "ROUTES": take("retrieve", "ROUTES", "EXPLICIT_PART", "EXPLICIT_SECTION",
                       "EXTRA_ABBREVIATIONS", "route"),
        "SYSTEM": take("pipeline", "SYSTEM"),
        "PARSE_CLAIMS": take("pipeline", "parse_claims"),
        "CHECK": take("verify", "UNITS", "NUMBER_WORDS", "NEGATION", "normalize", "numbers",
                      "Verdict", "check_claim"),
        "QUESTIONS": questions(),
    }  # fmt: skip
    for key, value in fill.items():
        assert template.count(f"<<{key}>>") == 1, key
        template = template.replace(f"<<{key}>>", value)
    out = []
    for n, piece in enumerate(template.split("\n~~~\n")):
        out.append(("code" if n % 2 else "markdown", piece.strip("\n")))
    return [c for c in out if c[1]]


def main() -> None:
    nb = {"cells": [], "nbformat": 4, "nbformat_minor": 5, "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
        "kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True, "isGpuEnabled": True}}}  # fmt: skip
    for n, (kind, text) in enumerate(cells()):
        cell = {
            "cell_type": kind,
            "id": f"c{n:02d}",
            "metadata": {},
            "source": text.splitlines(True),
        }
        nb["cells"].append(
            cell | ({"execution_count": None, "outputs": []} if kind == "code" else {})
        )
    out = ROOT / "notebooks" / "aerotrace_kaggle.ipynb"
    out.write_text(json.dumps(nb, indent=1, ensure_ascii=False), encoding="utf-8")
    print(out, len(nb["cells"]), "cells,", f"{out.stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
