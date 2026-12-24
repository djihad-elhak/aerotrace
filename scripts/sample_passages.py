"""Draw random passages (stratified by part) to write evaluation questions from.

Sampling first and writing second avoids choosing passages the system already finds.
"""

import random

from aerotrace.config import Settings
from aerotrace.parsing import chunk_section, load_corpus

QUOTA = {
    25: 28,
    29: 11,
    33: 12,
    27: 9,
    23: 8,
    21: 9,
    26: 3,
    35: 3,
    43: 2,
    45: 2,
    39: 1,
    36: 1,
    34: 1,
}


def main() -> None:
    rng = random.Random(2026)
    cfg = Settings()
    sections = load_corpus(cfg.corpus_dir)
    for part, n in QUOTA.items():
        ids = sorted(i for i, s in sections.items() if s.part == part and len(s.text.split()) >= 40)
        for sid in rng.sample(ids, n):
            big = [c for c in chunk_section(sections[sid], cfg.max_chunk_words)
                   if len(c.text.split()) >= 30]  # fmt: skip
            c = rng.choice(big)
            print(f"### {c.id} | {c.cite} | {c.title}\n{c.text}\n")


if __name__ == "__main__":
    main()
