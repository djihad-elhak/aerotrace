"""Private documents in the core: cutting pages into passages, and an index that only knows its own."""

import numpy as np

from aerotrace.library import PrivateIndex, chunk, split_pages

FOOT = "Company confidential, page {}"


def test_pages_headings_and_identifiers():
    pages = [
        "Heron manual\n1 Purpose\nThis covers the brake sys-\ntem. It has two channels.\n" + FOOT.format(1),
        "Heron manual\n2 Performance\nSYS-BRK-\n001. The brake shall stop the airplane. Component: BCU-20.\n"
        "SYS-BRK-002. The pressure shall reach 207 bar.\n" + FOOT.format(2),
    ]  # fmt: skip
    assert split_pages(pages) == [
        (1, "1 Purpose", "This covers the brake system. It has two channels."),
        (2, "2 Performance", "SYS-BRK-001. The brake shall stop the airplane. Component: BCU-20."),
        (2, "2 Performance", "SYS-BRK-002. The pressure shall reach 207 bar."),
    ]


def test_long_text_without_punctuation_is_cut_and_nothing_is_lost():
    words = [f"w{i}" for i in range(1000)]
    parts = split_pages([" ".join(words)])
    assert " ".join(t for _, _, t in parts).split() == words
    assert max(len(t.split()) for _, _, t in parts) <= 160


def test_the_statistics_of_words_come_only_from_permitted_passages():
    """A word that is rare for the reader must look rare, even if a hidden document repeats it."""
    alone = [chunk("a", "A", 0, 1, "", "The seal leaks."), chunk("a", "A", 1, 1, "", "Oil level.")]
    index = PrivateIndex(alone, np.zeros((2, 384), "float32"))
    assert "codename" not in index.bm25.vocab and index.bm25.scores("codename").max() == 0
