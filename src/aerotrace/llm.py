"""Language model back ends. Nothing is sent to a public API unless AEROTRACE_LLM_URL says so."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Protocol

import httpx

log = logging.getLogger("aerotrace")


class Unavailable(RuntimeError):
    """No model could answer: out of quota, too slow, or down."""


class LLM(Protocol):
    name: str

    def complete(self, messages: list[dict], schema: dict | None = None,
                 max_tokens: int = 256) -> str: ...  # fmt: skip


class OpenAICompatible:
    """vLLM, Ollama, llama.cpp server, or a hosted service such as Groq or Mistral."""

    THINKING = 1000  # extra tokens for models that reason before they answer

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "none",
        timeout: float = 120,
        effort: str | None = None,
    ):
        self.name, self.effort = model, effort
        self.patience = 20  # seconds it may wait when the server says "too many requests"
        self.formats = ["schema", "json", "words"]  # from strict to loose; refused ones are dropped
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.client = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {api_key}"})

    def complete(self, messages, schema=None, max_tokens=256):
        body = {
            "model": self.name,
            "messages": messages,
            "temperature": 0,
            "max_tokens": max_tokens,
        }
        if self.effort:
            body["reasoning_effort"] = self.effort
            if self.effort != "none":
                body["max_tokens"] += self.THINKING
        while schema:
            way = self.formats[0]
            r = self._post(self._ask_for(schema, way, body))
            if r.status_code not in (400, 422) or len(self.formats) == 1:
                return self._read(r)
            log.warning("%s refused the output format %r, trying the next one", self.name, way)
            self.formats = self.formats[1:]
        return self._read(self._post(body))

    @staticmethod
    def _ask_for(schema: dict, way: str, body: dict) -> dict:
        if way == "schema":
            strict = {"name": "answer", "schema": schema, "strict": True}
            return body | {"response_format": {"type": "json_schema", "json_schema": strict}}
        first, *rest = body["messages"]
        told = "\nReply with one JSON object only. It must follow this schema: " + json.dumps(
            schema
        )
        body = body | {"messages": [first | {"content": first["content"] + told}, *rest]}
        return body | {"response_format": {"type": "json_object"}} if way == "json" else body

    def _post(self, body: dict) -> httpx.Response:
        try:
            r = self.client.post(self.url, json=body)
            wait = r.headers.get("retry-after", "")
            seconds = float(wait) if wait.replace(".", "", 1).isdigit() else 1e9
            if r.status_code == 429 and seconds <= self.patience:
                time.sleep(seconds + 0.5)
                r = self.client.post(self.url, json=body)
            return r
        except httpx.HTTPError as e:
            raise Unavailable(f"{self.name}: {type(e).__name__}") from e

    def _read(self, r: httpx.Response) -> str:
        if r.status_code != 200:  # the body may repeat the request, so only the code is kept
            raise Unavailable(f"{self.name}: HTTP {r.status_code}")
        try:
            text = r.json()["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise Unavailable(f"{self.name}: unreadable reply") from e
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        if not text:  # it used all its tokens for thinking
            raise Unavailable(f"{self.name}: empty reply")
        return text


class Fallback:
    """Several models in order of preference. One that fails is left alone for a minute."""

    REST = 60

    def __init__(self, models: list[LLM]):
        self.models, self.resting = models, {}
        for m in models[:-1]:
            m.patience = 0  # the next model is faster than waiting
        self.name = models[0].name

    def complete(self, messages, schema=None, max_tokens=256):
        for i, m in enumerate(self.models):
            if self.resting.get(i, 0) > time.monotonic():
                continue
            try:
                out = m.complete(messages, schema, max_tokens)
            except Unavailable as e:
                log.warning("model skipped for %d s: %s", self.REST, e)
                self.resting[i] = time.monotonic() + self.REST
                continue
            self.name = m.name  # the one that really answered
            return out
        raise Unavailable("No language model is available right now")


class LlamaCpp:
    """In-process GGUF model, for laptops and disconnected machines without a server."""

    def __init__(self, path: Path, n_ctx: int = 8192):
        from llama_cpp import Llama

        self.name = path.stem
        self.lock = threading.Lock()  # one request at a time
        self.model = Llama(str(path), n_ctx=n_ctx, n_threads=os.cpu_count(), verbose=False, seed=0)

    def complete(self, messages, schema=None, max_tokens=256):
        fmt = {"type": "json_object", "schema": schema} if schema else None
        try:
            with self.lock:
                out = self.model.create_chat_completion(
                    messages, max_tokens=max_tokens, temperature=0, response_format=fmt
                )
        except ValueError as e:  # the text is longer than the model can read
            raise Unavailable(f"{self.name}: {e}") from e
        return out["choices"][0]["message"]["content"]


class Transformers:
    """A Hugging Face model on a GPU, for notebooks. No constrained decoding: the format is asked
    for in words, and pipeline.parse_claims() discards anything that does not follow it."""

    FORMAT = '\nReply with JSON only: {"claims": [{"source": "S1", "text": "..."}]}'

    def __init__(self, name: str):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.name = name
        self.tok = AutoTokenizer.from_pretrained(name)
        dtype = torch.float16 if torch.cuda.is_available() else torch.float32
        self.model = AutoModelForCausalLM.from_pretrained(name, dtype=dtype, device_map="auto")

    def complete(self, messages, schema=None, max_tokens=256):
        if schema:
            first, *rest = messages
            messages = [first | {"content": first["content"] + self.FORMAT}, *rest]
        batch = self.tok.apply_chat_template(
            messages, add_generation_prompt=True, enable_thinking=False, return_tensors="pt",
            return_dict=True,
        ).to(self.model.device)  # fmt: skip
        out = self.model.generate(**batch, max_new_tokens=max_tokens, do_sample=False)
        return self.tok.decode(out[0, batch["input_ids"].shape[1] :], skip_special_tokens=True)


def from_env(model_dir: Path) -> LLM | None:
    """Pick a back end from the environment; None means extractive answers only."""
    remote = [
        OpenAICompatible(url, os.environ.get(f"AEROTRACE_LLM{n}_MODEL", "default"),
                         os.environ.get(f"AEROTRACE_LLM{n}_KEY", "none"), timeout=60,
            effort=os.environ.get(f"AEROTRACE_LLM{n}_EFFORT") or None)
        for n in ("", "2", "3") if (url := os.environ.get(f"AEROTRACE_LLM{n}_URL"))
    ]  # fmt: skip
    if remote:
        return remote[0] if len(remote) == 1 else Fallback(remote)
    if name := os.environ.get("AEROTRACE_HF_MODEL"):
        return Transformers(name)
    gguf = sorted((model_dir / "llm").glob("*.gguf"))
    if gguf and os.environ.get("AEROTRACE_LLM") != "off":
        try:
            return LlamaCpp(gguf[0])
        except ImportError:
            return None
    return None
