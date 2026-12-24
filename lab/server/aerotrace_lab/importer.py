"""Read result files. A file is untrusted input: it is validated completely before any write."""

from __future__ import annotations

import json
from typing import Annotated, Any

import regex
from aerotrace.verify import normalize
from pydantic import BaseModel, ConfigDict, Field, ValidationError

Text = Annotated[str, Field(max_length=20_000)]
Short = Annotated[str, Field(max_length=300)]


class ImportProblem(ValueError):
    pass


class Claim(BaseModel):
    model_config = ConfigDict(extra="ignore")
    text: Text
    citation: Short | None = None
    kept: bool = True
    reason: Short = ""


class Item(BaseModel):
    model_config = ConfigDict(extra="ignore")
    question: Annotated[str, Field(max_length=64)]
    answered: bool
    answer: Text = ""
    correct: bool | None = None  # left out: the server scores the answer with the key facts
    claims: Annotated[list[Claim], Field(max_length=50)] = []
    latency_ms: Annotated[float, Field(ge=0, le=86_400_000)] | None = None


class SystemResult(BaseModel):
    system: Annotated[str, Field(min_length=1, max_length=60)]
    items: list[Item]


class ResultFile(BaseModel):
    """The open format: any program can produce it."""

    format: str
    model: Annotated[str, Field(max_length=200)]
    systems: Annotated[list[SystemResult], Field(min_length=1, max_length=20)]


def parse(raw: bytes, max_items: int) -> ResultFile:
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as e:
        raise ImportProblem("The file is not valid JSON.") from e
    if not isinstance(data, dict):
        raise ImportProblem("The file must contain one JSON object.")
    try:
        if data.get("format") == "aerotrace-results/1":
            out = ResultFile.model_validate(data)
        elif "rows" in data and "systems" in data:
            out = _from_evaluation(data)
        else:
            raise ImportProblem(
                "Unknown format. Use the file written by eval/run_answers.py, or aerotrace-results/1."
            )
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(x) for x in first["loc"])
        raise ImportProblem(f"Problem in the file at {where}: {first['msg']}") from e
    except (KeyError, TypeError, AttributeError) as e:
        raise ImportProblem("The evaluation file is incomplete.") from e
    if sum(len(s.items) for s in out.systems) > max_items:
        raise ImportProblem(f"The file holds more than {max_items} answers.")
    return out


def _from_evaluation(d: dict[str, Any]) -> ResultFile:
    """Convert the output of AeroTrace's own eval/run_answers.py."""
    systems = []
    for name in d["systems"]:
        items = []
        for r in d["rows"]:
            s = r["systems"][name]
            claims = [
                {"text": c["text"], "citation": c["cite"], "kept": c["ok"], "reason": c["reason"]}
                for c in r["claims"]
            ]
            if name == "naive_rag":  # this system shows every claim, checked or not
                claims = [c | {"kept": True, "reason": ""} for c in claims]
            elif not name.startswith("aerotrace"):
                claims = []
            answer = r["closed_book"] if name == "closed_book" else " ".join(
                c["text"] for c in claims if c["kept"])  # fmt: skip
            uses_model = name != "extractive"
            seconds = (0 if name == "closed_book" else r["retrieval_s"]) + (
                r["generation_s"] if uses_model and name != "closed_book" else 0
            )
            items.append({
                "question": r["id"], "answered": s["answered"], "answer": answer if s["answered"] else "",
                "correct": s["correct"] if r["gold"] else None, "claims": claims,
                "latency_ms": None if name == "closed_book" else seconds * 1000,
            })  # fmt: skip
        systems.append({"system": name, "items": items})
    return ResultFile.model_validate(
        {"format": "aerotrace-results/1", "model": d["model"], "systems": systems}
    )


def check_pattern(pattern: str) -> None:
    try:
        regex.compile(pattern)
    except regex.error as e:
        raise ImportProblem(f"Key fact {pattern!r} is not a valid pattern: {e}") from e


def score(answer: str, facts: list[str]) -> bool:
    """All key facts present. The timeout stops patterns that would hang the server."""
    text = normalize(answer)
    try:
        return bool(facts) and all(regex.search(f, text, timeout=0.2) for f in facts)
    except TimeoutError as e:
        raise ImportProblem("A key fact takes too long to evaluate. Simplify its pattern.") from e
