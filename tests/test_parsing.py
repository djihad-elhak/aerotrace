from aerotrace.parsing import chunk_section, parse_section

RAW = """Title 14 CFR — Part 25—AIRWORTHINESS STANDARDS: TRANSPORT CATEGORY AIRPLANES
Subpart X
## § 25.9999 Sample.

§ 25.9999 Sample.

{body}

[Doc. No. 1, 29 FR 18291, Dec. 24, 1964, as amended by Amdt. 25-23, 35 FR 5677, Apr. 8, 1970]
"""


def labels(body):
    return [p.label for p in parse_section(RAW.format(body="\n\n".join(body))).paragraphs]


def test_letter_i_after_h_is_a_letter():
    body = [f"({c}) Text." for c in "abcdefghij"]
    assert labels(body)[-2:] == ["(i)", "(j)"]


def test_i_under_a_number_is_roman():
    got = labels(["(b) A.", "(1) B.", "(i) C.", "(ii) D.", "(2) E.", "(c) F."])
    assert got == ["(b)", "(b)(1)", "(b)(1)(i)", "(b)(1)(ii)", "(b)(2)", "(c)"]


def test_several_labels_on_one_line():
    assert labels(["(a) (1) First.", "(2) Second."]) == ["(a)(1)", "(a)(2)"]


def test_source_note_is_metadata_not_text():
    s = parse_section(RAW.format(body="(a) Text."))
    assert s.amendments == [("25-23", "35 FR 5677", "Apr. 8, 1970")]
    assert "Amdt" not in s.text


def test_real_section_hierarchy(sections):
    paths = {p.path for p in sections["25.1309"].paragraphs}
    assert ("b", "5", "iii") in paths and ("b", "1", "ii") in paths


def test_chunks_cover_every_paragraph_once(sections, settings):
    for s in sections.values():
        got = [p for c in chunk_section(s, settings.max_chunk_words) for p in c.paths]
        want = [p.path for p in s.paragraphs]
        missing = [p for p in want if p not in got]
        assert all("[Reserved]" in q.text for q in s.paragraphs if q.path in missing), s.id
        assert len(got) <= len(want)


def test_corpus_size(sections):
    assert len(sections) == 1369
