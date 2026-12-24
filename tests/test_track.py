import sys
from pathlib import Path

import pytest

pytest.importorskip("mlflow")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import track  # noqa: E402

RESULTS = track.ROOT / "eval" / "results"


def tags(correct, wrong, questions="q"):
    return {"correct": str(correct), "false_answers": str(wrong), "questions": questions}


def test_the_rule():
    champion = tags(45, 0)
    assert track.reasons_against(tags(49, 0), champion) == []
    assert "false answers" in track.reasons_against(tags(52, 1), champion)[0]
    assert "correct" in track.reasons_against(tags(44, 0), champion)[0]
    assert track.reasons_against(tags(45, 0), champion) == ["it is not better"]
    assert "same questions" in track.reasons_against(tags(50, 0, "other"), champion)[0]


def test_real_results_end_to_end(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'm.db'}")
    monkeypatch.chdir(tmp_path)
    for name, code in (("Qwen3-4B-Q4-K-M", 0), ("Qwen-Qwen3-8B", 0), ("Qwen3-0.6B-Q4-K-M", 1)):
        track.log(RESULTS / f"answers_test_{name}.json")
        assert track.promote() == code, name
    champion = track.setup().get_model_version_by_alias("aerotrace", "champion")
    assert champion.tags["model"] == "Qwen/Qwen3-8B"
    assert "Champion stays version 2" in capsys.readouterr().out
