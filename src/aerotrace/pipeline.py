"""Question -> passages -> generated claims -> verified claims, or an explicit refusal."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from typing import Any

from .config import Settings
from .library import PrivateIndex
from .llm import LLM, Unavailable
from .parsing import load_corpus
from .retrieve import Hit, Retriever
from .verify import check_claim, finish

SYSTEM = (
    "You answer questions about airworthiness regulations for engineers. "
    "Use only the numbered passages. Write one to three short factual claims that answer the "
    "question directly, reusing the exact numbers and terms of the passage. Each claim names "
    "the passage it comes from. Write complete sentences. If the passages do not answer the "
    "question, return no claims."
)
REWRITE = (
    "Rewrite the new question so that it can be understood without the conversation. Keep its "
    "meaning and its words. Add only what is missing, such as the subject or the type of aircraft. "
    "If it is already complete, return it unchanged."
)
# Baselines, for comparison only: the same model without this system's safeguards
ALONE = "You answer questions about US airworthiness regulations (14 CFR) in one or two short sentences."
PLAIN = "Answer the question in one or two short sentences, using the passages."


@dataclass
class Claim:
    text: str
    citation: str | None
    supported: bool
    reason: str
    document: dict | None = None  # the private document and page, None for a regulation


def where(h: Hit) -> dict | None:
    """Which private document and page a passage comes from."""
    document = getattr(h.chunk, "document", None)
    return {"id": document, "page": h.chunk.page, "passage": h.chunk.id} if document else None


@dataclass
class Answer:
    question: str
    status: str  # "answered" | "extract" | "refused"
    text: str
    claims: list[Claim] = field(default_factory=list)
    rejected: list[Claim] = field(default_factory=list)
    # Official wording, word for word: the passages cited by the claims, or the best passage.
    sources: list[dict] = field(default_factory=list)
    passages: list[dict] = field(default_factory=list)
    confidence: float = 0.0
    timings: dict[str, float] = field(default_factory=dict)
    model: str | None = None  # the one that wrote the claims, None if none did
    model_unavailable: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def schema_for(n: int) -> dict:
    """Constrained decoding: the model can only cite passages that were really provided."""
    return {
        "type": "object",
        "properties": {
            "claims": {
                "type": "array",
                # No minItems: in the final test, the freedom to return nothing is what cut false answers
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "source": {"type": "string", "enum": [f"S{i + 1}" for i in range(n)]},
                        # No maxLength: llama.cpp expands it into a grammar that is too deep.
                        "text": {"type": "string"},
                    },
                    "required": ["source", "text"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["claims"],
        "additionalProperties": False,
    }


def build_messages(question: str, hits: list[Hit]) -> list[dict]:
    blocks = "\n\n".join(
        f"[S{i}] {h.chunk.cite} {h.chunk.title}\n{h.chunk.text}" for i, h in enumerate(hits, 1)
    )
    user = f"Passages:\n{blocks}\n\nQuestion: {question}\nReturn JSON. /no_think"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def parse_claims(raw: str) -> list[tuple[str, str]]:
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    start, end = raw.find("{"), raw.rfind("}")
    try:
        items = json.loads(raw[start : end + 1]).get("claims", [])
        return [(str(c["source"]), str(c["text"]).strip()) for c in items if c.get("text")]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def judge(retriever: Retriever, question: str, text: str, source: Hit | None,
          settings: Settings) -> Claim:  # fmt: skip
    """Grounded in the cited passage AND relevant to the question, or not shown."""
    v = check_claim(text, source.chunk.text if source else None, settings.min_support)
    if source is None or not v.supported:
        return Claim(text, source.chunk.cite if source else None, False, v.reason)
    if retriever.relevance(question, text, source.chunk) < settings.min_score:
        return Claim(text, source.chunk.cite, False, "true, but does not answer the question")
    return Claim(text, source.chunk.cite, True, v.reason)


class Pipeline:
    def __init__(self, settings: Settings | None = None, llm: LLM | None = None):
        self.settings = settings or Settings()
        self.sections = load_corpus(self.settings.corpus_dir)
        self.retriever = Retriever(self.sections, self.settings)
        self.llm = llm

    def ask(self, question: str) -> Answer:
        for name, value in self.steps(question):
            if name == "answer":
                return value
        raise AssertionError("steps() always ends with an answer")

    def steps(self, question: str, rules: bool = True,
              private: PrivateIndex | None = None) -> Iterator[tuple[str, Any]]:  # fmt: skip
        """The same work as ask(), telling what happens: searched, writing, checked, answer."""
        cfg = self.settings
        question = question.strip()
        if not question:
            raise ValueError("The question is empty")
        t0, trace = time.perf_counter(), {}
        hits = self._find(question, rules, private, trace)
        timings = {"retrieval_s": round(time.perf_counter() - t0, 3)}
        passages = [
            {"citation": h.chunk.cite, "title": getattr(h.chunk, "heading", h.chunk.title), "part": h.chunk.part,
             "score": round(h.score, 2), "text": h.chunk.text, "document": where(h)} | ranks
            for h, ranks in zip(hits, trace["ranks"], strict=True)
        ]  # fmt: skip
        best = hits[0].score if hits else -99.0
        result = Answer(question, "refused", "", passages=passages, confidence=round(best, 2),
                        timings=timings)  # fmt: skip
        yield "searched", {k: v for k, v in trace.items() if k != "ranks"} | {
            "passages": passages, "best": round(best, 2), "needed": cfg.min_score,
            "relevant": best >= cfg.min_score}  # fmt: skip
        cited: dict[str, Hit] = {}
        if self.llm:
            yield "writing", {"model": self.llm.name}
            t0 = time.perf_counter()
            try:
                raw = self.llm.complete(build_messages(question, hits), schema_for(len(hits)))
                result.model = self.llm.name
            except Unavailable:
                raw, result.model_unavailable = "", True
            timings["generation_s"] = round(time.perf_counter() - t0, 3)
            seen: set[str] = set()
            for source, text in parse_claims(raw):
                n = int(source[1:]) - 1 if re.fullmatch(r"S\d+", source) else -1
                hit = hits[n] if 0 <= n < len(hits) else None
                text = finish(text, hit.chunk.text) if hit else text
                if text.lower() in seen:
                    continue
                seen.add(text.lower())
                claim = judge(self.retriever, question, text, hit, cfg)
                (result.claims if claim.supported else result.rejected).append(claim)
                if claim.supported:
                    claim.document = where(hit)
                    cited[hit.chunk.id] = hit
            yield "checked", {"kept": len(result.claims), "removed": len(result.rejected)}
        if result.claims:
            result.status = "answered"
            result.text = " ".join(f"{c.text} [{c.citation}]" for c in result.claims)
        elif best < cfg.min_score:
            result.text = (
                "No answer: nothing in the searched texts is relevant enough. "
                "The closest passages are listed for information only."
            )
        else:  # no model, or nothing survived the checks: the closest passage, which is not an answer
            result.status = "extract"
            result.text = f"{hits[0].chunk.cite}: {hits[0].chunk.text}"
            cited = {hits[0].chunk.id: hits[0]}
        result.sources = [
            {"citation": h.chunk.cite, "text": h.chunk.text, "document": where(h)}
            for h in cited.values()
        ]
        yield "answer", result

    def _find(self, question: str, rules: bool, private: PrivateIndex | None,
              trace: dict) -> list[Hit]:  # fmt: skip
        """The best passages of the regulations and of the documents, on one relevance scale."""
        hits = self.retriever.search(question, self.settings.top_k, trace=trace) if rules else []
        if private is None:
            return hits
        pairs = list(zip(hits, trace.get("ranks", []), strict=True))
        found, told = private.search(self.retriever, question)
        for key in ("searched", "of", "read"):
            trace[key] = trace.get(key, 0) + told[key]
        trace |= {"parts": trace.get("parts", []), "expanded": told["expanded"],
                  "private": told["searched"]}  # fmt: skip
        pairs = sorted(pairs + found, key=lambda x: -x[0].score)[: self.settings.top_k]
        trace["ranks"] = [ranks for _, ranks in pairs]
        return [hit for hit, _ in pairs]

    def standalone(self, question: str, history: list[dict]) -> str:
        """ "And for helicopters?" -> a question that can be searched on its own."""
        if not (history and self.llm):
            return question
        past = "\n".join(f"Q: {h['question'][:300]}\nA: {h['answer'][:400]}" for h in history[-2:])
        user = f"{past}\n\nNew question: {question}\nReturn JSON. /no_think"
        schema = {"type": "object", "properties": {"question": {"type": "string"}},
                  "required": ["question"], "additionalProperties": False}  # fmt: skip
        try:
            raw = self.llm.complete([{"role": "system", "content": REWRITE},
                                     {"role": "user", "content": user}], schema, 120)  # fmt: skip
            new = str(json.loads(raw[raw.find("{") : raw.rfind("}") + 1])["question"]).strip()
        except (Unavailable, ValueError, KeyError, TypeError):
            return question
        return new if 3 <= len(new) <= 500 else question

    def without_checks(self, question: str, passages: list[dict]) -> dict[str, str | None]:
        """What the same model says alone, and with the passages but no threshold and no checks."""
        blocks = "\n\n".join(
            f"[S{i}] {p['citation']} {p['title']}\n{p['text']}" for i, p in enumerate(passages, 1)
        )
        out = {}
        for name, system, user in (
            ("closed_book", ALONE, question),
            ("naive_rag", PLAIN, f"Passages:\n{blocks}\n\nQuestion: {question}"),
        ):
            try:
                raw = self.llm.complete([{"role": "system", "content": system},
                                         {"role": "user", "content": user + " /no_think"}], None, 160)  # fmt: skip
                out[name] = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
            except Unavailable:
                out[name] = None
        return out
