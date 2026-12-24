import shutil
import subprocess

import pytest

from aerotrace import refresh
from aerotrace.config import PART_NAMES, ROOT
from aerotrace.parsing import load_corpus

CORPUS = ROOT / "data" / "corpus"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                   check=True, capture_output=True)  # fmt: skip


@pytest.fixture
def source(tmp_path):
    """A small local copy of the public source, as a git repository."""
    repo = tmp_path / "upstream"
    for part in PART_NAMES:
        files = sorted((CORPUS / f"part-{part}").glob("sec-*.txt"))
        keep = files[:60] + [f for f in files if f.name in ("sec-25.631.txt", "sec-25.571.txt")]
        (repo / "parts" / f"part-{part}").mkdir(parents=True)
        for f in keep:
            shutil.copy(f, repo / "parts" / f"part-{part}")
    git(repo.parent, "init", "-q", str(repo))
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "first")
    return repo


def test_a_changed_number_is_reported_and_published(tmp_path, source):
    store = tmp_path / "store"
    v1 = refresh.fetch(store, str(source))
    assert refresh.fetch(store, str(source)) == v1  # running it twice changes nothing
    refresh.publish(store, v1, {})
    f = source / "parts" / "part-25" / "sec-25.631.txt"
    f.write_text(f.read_text().replace("8-pound", "10-pound"))
    git(source, "commit", "-qam", "amendment")

    v2 = refresh.fetch(store, str(source))
    old, new = load_corpus(refresh.current(store)), load_corpus(store / "versions" / v2)
    assert refresh.check(old, new) == []
    report = refresh.compare(old, new)
    (change,) = report["changed"]
    assert (change["section"], change["numbers_removed"], change["numbers_added"]) == (
        "25.631",
        ["8"],
        ["10"],
    )
    refresh.publish(store, v2, report)
    assert "10-pound" in load_corpus(store / "current")["25.631"].text
    refresh.rollback(store, v1)
    assert "8-pound" in load_corpus(store / "current")["25.631"].text


def test_an_incomplete_download_is_refused(source, tmp_path):
    store = tmp_path / "store"
    old = load_corpus(store / "versions" / refresh.fetch(store, str(source)))
    new = {k: s for k, s in old.items() if s.part != 33}
    problems = refresh.check(old, new)
    assert any("disappeared" in p for p in problems) and "no section left in part 33" in problems


def test_old_versions_are_removed_but_never_the_one_in_use(tmp_path):
    for n in range(6):
        (tmp_path / "versions" / f"v{n}").mkdir(parents=True)
        refresh.publish(tmp_path, f"v{n}", {})
    left = {p.name for p in (tmp_path / "versions").iterdir()}
    assert len(left) == refresh.KEEP and refresh.current(tmp_path).name == "v5"
