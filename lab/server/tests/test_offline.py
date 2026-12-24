"""Offline mode: it refuses an outside model, and the check notices a way out."""

import socket
import threading

import pytest
from aerotrace.config import Settings as Core
from aerotrace.llm import Fallback, OpenAICompatible

from aerotrace_lab import assistant, offline
from aerotrace_lab.settings import Settings, get_settings

INSIDE = OpenAICompatible("http://10.43.0.9:8000/v1", "inside")
OUTSIDE = OpenAICompatible("https://api.groq.com/openai/v1", "outside")
needs_models = pytest.mark.skipif(
    not (Core().model_dir / "reranker" / "model.onnx").exists(), reason="search models are missing"
)


@needs_models
@pytest.mark.parametrize("llm", [OUTSIDE, Fallback([INSIDE, OUTSIDE])])
def test_the_server_does_not_start_with_an_outside_model(monkeypatch, llm):
    """Also when the outside model is only the reserve: that is when nobody looks."""
    monkeypatch.setattr(get_settings(), "assistant", True)
    monkeypatch.setattr(get_settings(), "offline", True)
    monkeypatch.setattr(assistant, "from_env", lambda _: llm)
    assistant.assistant.cache_clear()
    with pytest.raises(RuntimeError, match="outside"):
        assistant.assistant()
    assistant.assistant.cache_clear()


def test_contradicting_settings_are_refused():
    with pytest.raises(ValueError, match="contradict"):
        Settings(offline=True, private_to_outside_model=True)


@pytest.fixture
def closed(monkeypatch):
    """Everything blocked, and a model that answers."""
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(offline, "WAYS_OUT", [("a closed port", "tcp", "127.0.0.1", 9)])
    monkeypatch.setattr(offline, "resolves", lambda _: False)
    monkeypatch.setattr(offline, "model_answers", lambda: "ready")


def test_the_check_passes_only_when_all_is_closed(closed, capsys):
    assert offline.main() == 0
    assert "OPEN" not in capsys.readouterr().out


def test_the_check_notices_each_way_out(closed, monkeypatch, capsys):
    with socket.create_server(("127.0.0.1", 0)) as web:
        way = ("a web server", "tcp", "127.0.0.1", web.getsockname()[1])
        monkeypatch.setattr(offline, "WAYS_OUT", [way])
        assert offline.main() == 1 and "OPEN     a web server" in capsys.readouterr().out
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as names:
        names.bind(("127.0.0.1", 0))
        reply = threading.Thread(target=lambda: names.sendto(b"x", names.recvfrom(512)[1]))
        reply.start()
        assert offline.reaches("udp", "127.0.0.1", names.getsockname()[1])
        reply.join()
    monkeypatch.setattr(offline, "WAYS_OUT", [])
    monkeypatch.setattr(offline, "resolves", lambda _: True)
    assert offline.main() == 1
    monkeypatch.setattr(offline, "resolves", lambda _: False)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:3128")
    assert offline.main() == 1
    monkeypatch.delenv("HTTPS_PROXY")
    monkeypatch.setattr(offline, "model_answers", lambda: None)
    assert offline.main() == 1  # closed but useless is not a success


def test_the_guard_waits_for_the_rules(closed, monkeypatch, capsys):
    tries = iter([True, True, True])
    monkeypatch.setattr(offline, "reaches", lambda *_, **__: next(tries, False))
    assert offline.wait_closed(calm=0.3) == 0 and "closed" in capsys.readouterr().out
    monkeypatch.setattr(offline, "reaches", lambda *_, **__: True)
    assert offline.wait_closed(patience=0.5) == 1
