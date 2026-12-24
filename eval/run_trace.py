"""Does the reader find every link that a real specification states?

The WARC Tools specifications (three public PDF files) say things such as "SRS 1-3 >> satisfies FR 1".
The list below was typed from the pages, not produced by the code. The reader was improved on these same
files, so the score says that it can read them, not that it reads every format.

    pip install -e lab/server && python eval/run_trace.py ../tracer      (see run_links.py)
"""

import sys
from pathlib import Path

from aerotrace_lab.library import read_pdf

from aerotrace.library import chunk, split_pages
from aerotrace.trace import build
from common import save
from run_links import warc

STATED = (
    "1-3:1 4-6:2 7:3 8-10:4 11-14:5,6 15:7 16-19:8-12 20:13 21-26:14-16 27-28:17 29-30:18 32:20 "
    "33-36:21 37:22 38:23 39-40:24,N14 41-43:25 44:26 45-46:27 47:28 48:29 49-50:30 51:31 "
    "52-53:32-33 54:34 55:35 56-57:36-37 58-59:38,N12,N18 60:39,N19 61:40,N20 62:41 63-64:42,N20 "
    "65-66:N1 67-68:N2 69-73:N3,N6,N7 74:N4 75:N5 76:N8 77:N9 78:N10 79-80:N11 81:N13 82-83:N15 "
    "84-87:N16 88-89:N17"
)


def spread(text: str) -> list[int]:
    a, _, b = text.partition("-")
    return list(range(int(a), int(b or a) + 1))


def stated() -> set[tuple[str, str]]:
    out = set()
    for line in STATED.split():
        low, high = line.split(":")
        for h in high.split(","):
            series = "NFR" if h.startswith("N") else "FR"
            out |= {
                (f"SRS {a}", f"{series} {b}") for a in spread(low) for b in spread(h.strip("N"))
            }
    return out


def main() -> None:
    data = Path(sys.argv[1]) / "res" / "datasets"
    chunks = []
    for name in ("warc_tools_frs", "warc_tools_nfr", "warc_tools_srs"):
        pages = read_pdf((data / "SAMPLE_WARC" / "Originals" / f"{name}.pdf").read_bytes())
        chunks += [chunk(name, name, i, *p) for i, p in enumerate(split_pages(pages))]
    t, want = build(chunks), stated()
    high, low, _ = warc(data)
    out = {
        "requirements_published": len(high) + len(low), "requirements_read": len(t.items),
        "links_stated": len(want), "links_read": len(t.links), "links_right": len(want & t.links),
        "extra": sorted(t.links - want), "defined_twice": t.twice,
    }  # fmt: skip
    for k, v in out.items():
        print(f"{k}: {v}")
    save("trace.json", out)


if __name__ == "__main__":
    main()
