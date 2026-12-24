import pytest

from aerotrace.config import Settings
from aerotrace.parsing import load_corpus


@pytest.fixture(scope="session")
def settings():
    return Settings()


@pytest.fixture(scope="session")
def sections(settings):
    return load_corpus(settings.corpus_dir)


@pytest.fixture(scope="session")
def has_models(settings):
    if not (settings.model_dir / "reranker" / "model.onnx").exists():
        pytest.skip("model files are missing: run scripts/fetch_models.py")
