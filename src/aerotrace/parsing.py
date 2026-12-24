"""Turn one plain-text file per CFR section into labelled paragraphs and citable chunks.

The legal hierarchy is (a) -> (1) -> (i) -> (A). A citation such as § 25.1309(b)(5)(iii)
must point at one exact paragraph, so the hierarchy is kept all the way to the index.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

LABEL = re.compile(r"^\(([a-z]{1,5}|[A-Z]|\d{1,2})\)\s*")
AMENDMENT = re.compile(
    r"Amdt\.? (?:Nos?\. )?(\d+[A-Z]?-\d+[A-Z]?),? (\d+ FR \d+), ([A-Z][a-z]+\.? \d+, \d{4})"
)
ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii",
         "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx"]  # fmt: skip


@dataclass(frozen=True)
class Paragraph:
    path: tuple[str, ...]  # ("b", "5", "iii"); empty for unlabelled text
    text: str

    @property
    def label(self) -> str:
        return "".join(f"({p})" for p in self.path)


@dataclass
class Section:
    id: str  # "25.1309"
    part: int
    title: str
    subpart: str
    paragraphs: list[Paragraph]
    amendments: list[tuple[str, str, str]] = field(default_factory=list)  # (number, FR cite, date)

    @property
    def text(self) -> str:
        return "\n".join(f"{p.label} {p.text}".strip() for p in self.paragraphs)


@dataclass(frozen=True)
class Chunk:
    id: str  # "25.1309#2"
    section: str
    part: int
    title: str
    cite: str  # "§ 25.1309(b)"
    paths: tuple[tuple[str, ...], ...]
    text: str


def _levels(labels: list[str], following: str | None, stack: list[str | None]) -> list[int]:
    """Assign a depth (0..3) to each label found at the start of a line.

    "(i)" is ambiguous: the letter after (h), or the first roman numeral. The current
    position in the hierarchy and the next label in the file decide.
    """
    out = []
    current = list(stack)
    for n, lab in enumerate(labels):
        nxt = labels[n + 1] if n + 1 < len(labels) else following
        if lab.isdigit():
            level = 1
        elif lab.isupper():
            level = 3
        elif lab in ROMAN:
            letter, roman = current[0], current[2]
            is_next_roman = (
                roman in ROMAN and ROMAN.index(roman) + 1 < len(ROMAN)
                and ROMAN[ROMAN.index(roman) + 1] == lab
            )  # fmt: skip
            is_next_letter = (
                len(lab) == 1
                and letter is not None
                and len(letter) == 1
                and (ord(lab) == ord(letter) + 1)
            )
            if len(lab) > 1 or is_next_roman:
                level = 2
            elif lab == "i" and current[1] is not None:
                level = 0 if is_next_letter and nxt != "ii" else 2
            else:
                level = 0
        else:
            level = 0
        out.append(level)
        current[level] = lab
        for deeper in range(level + 1, 4):
            current[deeper] = None
    return out


def _leading_labels(line: str) -> tuple[list[str], str]:
    labels = []
    while (m := LABEL.match(line)) and (
        m[1].isdigit() or m[1].isupper() or len(m[1]) == 1 or m[1] in ROMAN or m[1] in ("aa", "bb")
    ):
        labels.append(m[1])
        line = line[m.end() :]
    return labels, line


def parse_section(raw: str) -> Section | None:
    head = re.search(r"^## § (\d+)\.(\d+[a-z]?)\s*(.*)$", raw, re.M)
    if not head:
        return None
    part, sec_id, title = int(head[1]), f"{head[1]}.{head[2]}", head[3].strip().rstrip(".")
    before = [ln.strip() for ln in raw[: head.start()].splitlines() if ln.strip()]
    subpart = before[1] if len(before) > 1 else ""
    lines = [ln.strip() for ln in raw[head.end() :].splitlines() if ln.strip()]
    if lines and lines[0].startswith("§"):
        lines = lines[1:]

    amendments = [m.groups() for ln in lines if ln.startswith("[") for m in AMENDMENT.finditer(ln)]
    body = []
    for ln in lines:
        if ln.startswith("[") and re.search(r"FR|Amdt|Doc\.", ln):
            break  # the source note closes the regulatory text
        if ln.startswith("Editorial Note"):
            break
        if re.match(r"\(Secs?\. \d", ln):
            continue  # statutory authority citation, not a requirement
        body.append(ln)

    split = [_leading_labels(ln) for ln in body]
    stack: list[str | None] = [None] * 4
    paragraphs = []
    for i, (labels, text) in enumerate(split):
        following = next((s[0][0] for s in split[i + 1 :] if s[0]), None)
        for lab, level in zip(labels, _levels(labels, following, stack), strict=True):
            stack[level] = lab
            stack[level + 1 :] = [None] * (3 - level)
        # Unlabelled text after a label continues the paragraph that is open.
        path = tuple(s for s in stack if s is not None)
        if text:
            paragraphs.append(Paragraph(path, text))
    return Section(sec_id, part, title, subpart, paragraphs, amendments)


def load_corpus(corpus_dir: Path) -> dict[str, Section]:
    sections = {}
    for f in sorted(corpus_dir.glob("part-*/sec-*.txt")):
        s = parse_section(f.read_text(encoding="utf-8"))
        if s and s.paragraphs and "[Reserved]" not in s.title:
            sections[s.id] = s
    if not sections:
        raise FileNotFoundError(f"No section files under {corpus_dir}")
    return sections


def _words(paras: Iterable[Paragraph]) -> int:
    return sum(len(p.text.split()) for p in paras)


def _common(paths: list[tuple[str, ...]]) -> tuple[str, ...]:
    out = []
    for level in zip(*paths, strict=False):
        if len(set(level)) != 1:
            break
        out.append(level[0])
    return tuple(out)


def _split(paras: list[Paragraph], depth: int, limit: int) -> list[list[Paragraph]]:
    """Cut at the highest level of the hierarchy that respects the size limit."""
    if _words(paras) <= limit or len(paras) == 1:
        return [paras]
    groups: list[list[Paragraph]] = []
    for p in paras:
        key = p.path[: depth + 1]
        if groups and groups[-1][0].path[: depth + 1] == key and len(key) == depth + 1:
            groups[-1].append(p)
        else:
            groups.append([p])
    if len(groups) == 1:
        if depth < 3:
            return _split(paras, depth + 1, limit)
        half = len(paras) // 2
        return _split(paras[:half], depth, limit) + _split(paras[half:], depth, limit)
    out: list[list[Paragraph]] = []
    for g in groups:
        for piece in _split(g, min(depth + 1, 3), limit):
            # Below the top level, pack small neighbours together to keep context.
            if out and depth > 0 and _words(out[-1]) + _words(piece) <= limit:
                out[-1] = out[-1] + piece
            else:
                out.append(piece)
    return out


def chunk_section(s: Section, limit: int) -> list[Chunk]:
    # Merge very short neighbouring top-level paragraphs, unless they form a legal unit.
    pieces = [s.paragraphs] if _words(s.paragraphs) <= limit else _split(s.paragraphs, 0, limit)
    if all(not p.path for p in s.paragraphs):  # definition lists: pack lines
        packed: list[list[Paragraph]] = []
        for p in s.paragraphs:
            if packed and _words(packed[-1]) + _words([p]) <= limit // 2:
                packed[-1].append(p)
            else:
                packed.append([p])
        pieces = packed
    chunks = []
    for n, piece in enumerate(pieces):
        paths = [p.path for p in piece]
        common = _common(paths)
        # Repeat the parent lead-in ("The airplane must be designed so that:") for context.
        lead = []
        for d in range(len(common) + 1):
            parent = next((p for p in s.paragraphs if p.path == common[:d]), None)
            if parent and parent not in piece and len(parent.text.split()) <= 60:
                lead.append(f"{parent.label} {parent.text}".strip())
        if all("[Reserved]" in p.text for p in piece):
            continue
        body = lead + [f"{p.label} {p.text}".strip() for p in piece]
        cite = f"§ {s.id}" + "".join(f"({c})" for c in common)
        chunks.append(
            Chunk(f"{s.id}#{n}", s.id, s.part, s.title, cite, tuple(paths), "\n".join(body))
        )
    return chunks
