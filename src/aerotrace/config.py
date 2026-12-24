"""All tunable settings in one place. Thresholds come from the dev split (see eval/)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(os.environ.get("AEROTRACE_HOME", Path(__file__).resolve().parents[2]))


@dataclass(frozen=True)
class Settings:
    corpus_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("AEROTRACE_CORPUS", ROOT / "data" / "corpus"))
    )
    cache_dir: Path = ROOT / ".cache"
    model_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("AEROTRACE_MODELS", ROOT / "models"))
    )
    # Chunking
    max_chunk_words: int = 200
    # Retrieval
    n_candidates: int = 50  # taken from each retriever before fusion
    n_rerank: int = 30  # fused candidates scored by the cross-encoder
    rrf_k: int = 60
    top_k: int = 5  # passages given to the generator
    # Refusal: minimum cross-encoder logit of the best passage (chosen on dev only)
    min_score: float = 0.25
    # Verification: minimum share of a claim's content words found in its source
    min_support: float = 0.6


PART_NAMES = {
    1: "Definitions and abbreviations",
    21: "Certification procedures for products and articles",
    23: "Normal category airplanes",
    25: "Transport category airplanes",
    26: "Continued airworthiness, transport category airplanes",
    27: "Normal category rotorcraft",
    29: "Transport category rotorcraft",
    33: "Aircraft engines",
    34: "Fuel venting and exhaust emissions, turbine engines",
    35: "Propellers",
    36: "Noise standards",
    39: "Airworthiness directives",
    43: "Maintenance, preventive maintenance, rebuilding, alteration",
    45: "Identification and registration marking",
}
