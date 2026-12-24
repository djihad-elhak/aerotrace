"""One object shared by the API, the MCP server and the command line."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from .config import ROOT, Settings
from .impact import ImpactAnalyzer, load_test_sheets
from .llm import LLM, from_env
from .metrics import Monitor
from .pipeline import Pipeline


class Service:
    def __init__(self, settings: Settings | None = None, llm: LLM | None = None,
                 sheets_file: Path | None = None, log_file: Path | None = None):  # fmt: skip
        self.settings = settings or Settings()
        self.pipeline = Pipeline(self.settings, llm or from_env(self.settings.model_dir))
        self.analyzer = ImpactAnalyzer(self.pipeline.sections)
        sheets_file = sheets_file or ROOT / "data" / "demo" / "test_sheets.csv"
        self.sheets = load_test_sheets(sheets_file) if sheets_file.exists() else []
        default_log = self.settings.cache_dir / "audit.jsonl"
        self.log_file = log_file or Path(os.environ.get("AEROTRACE_AUDIT", default_log))
        self.monitor = Monitor()
        self.lock = threading.Lock()  # the in-process model handles one request at a time

    def info(self) -> dict:
        r = self.pipeline.retriever
        return {
            "status": "ok",
            "sections": len(self.pipeline.sections),
            "chunks": len(r.chunks),
            "references": len(self.analyzer.graph.edges),
            "model": self.pipeline.llm.name if self.pipeline.llm else "none (verbatim extracts)",
        }

    def ask(self, question: str) -> dict:
        with self.lock:
            answer = self.pipeline.ask(question).to_dict()
            self.monitor.observe(answer)
            self._audit({
                "question": question, "status": answer["status"], "text": answer["text"],
                "confidence": answer["confidence"],
                "citations": [c["citation"] for c in answer["claims"]],
                "rejected": answer["rejected"],
                "model": self.pipeline.llm.name if self.pipeline.llm else None,
            })  # fmt: skip
        return answer

    def impact(self, citation: str, k: int = 10) -> dict:
        return self.analyzer.analyze(citation, self.sheets, k)

    def section(self, section_id: str) -> dict:
        s = self.pipeline.sections.get(section_id)
        if s is None:
            raise KeyError(f"§ {section_id} is not in the indexed corpus")
        return {"id": s.id, "title": s.title, "part": s.part, "subpart": s.subpart, "text": s.text,
                "amendments": [f"Amdt. {n}, {fr}, {d}" for n, fr, d in s.amendments]}  # fmt: skip

    def _audit(self, record: dict) -> None:
        """Append-only trace: every answer can be replayed and justified later."""
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        record = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())} | record
        with self.log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
