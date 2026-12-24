"""Configuration, read from the environment (prefix LAB_). Unsafe production values stop startup."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LAB_", env_file=".env", extra="ignore")

    env: str = "development"  # "production" turns on secure cookies, HSTS, and hides the API docs
    database_url: str = f"sqlite:///{SERVER_DIR / 'lab.db'}"
    database_login: Literal["", "azure"] = ""  # azure: a short-lived token, no password
    public_url: str = "http://127.0.0.1:8080"
    web_dir: Path = SERVER_DIR.parent / "web" / "dist"
    secret_key: str = "development-only-key"  # noqa: S105  encrypts two-factor secrets
    demo: bool = False  # public read-only demo: one shared guest, throwaway database
    metrics_port: int = 0  # Prometheus metrics on their own port, never on the public one
    trust_proxy: bool = False  # read the client address from X-Forwarded-For (behind Caddy only)

    # The assistant. Its models are set with AEROTRACE_LLM_URL, _MODEL and _KEY (see ops/README.md)
    assistant: bool = True  # needs the search models: python scripts/fetch_models.py
    ai_calls_per_day: int = 400  # requests to the language model, all people together
    ai_calls_per_person: int = 60
    ai_at_once: int = 2  # answers written at the same time; others wait

    # Private documents. Their text goes only to a model inside your network, unless you allow it.
    private_to_outside_model: bool = False
    # true: the server refuses to start if a model is outside this network (see ops/README.md)
    offline: bool = False
    max_documents: int = 200  # per workspace
    max_pages: int = 300  # per document

    session_idle_hours: int = 12
    session_max_days: int = 14
    invite_days: int = 7
    login_window_minutes: int = 15
    login_max_per_account: int = 8
    login_max_per_address: int = 40
    max_upload_mb: int = 20
    max_items_per_import: int = 20_000

    @property
    def production(self) -> bool:
        return self.env == "production"

    @property
    def cookie_name(self) -> str:
        # The __Host- prefix makes browsers refuse the cookie unless it is Secure and host-only.
        return "__Host-lab_session" if self.production else "lab_session"

    @model_validator(mode="after")
    def _safe_in_production(self):
        if self.offline and self.private_to_outside_model:
            raise ValueError("LAB_OFFLINE and LAB_PRIVATE_TO_OUTSIDE_MODEL contradict each other")
        if self.production:
            if not self.public_url.startswith("https://"):
                raise ValueError("LAB_PUBLIC_URL must start with https:// in production")
            if self.database_url.startswith("sqlite") and not self.demo:
                raise ValueError("Use PostgreSQL in production (LAB_DATABASE_URL)")
            if len(self.secret_key) < 32:
                raise ValueError("Set LAB_SECRET_KEY to at least 32 random characters")
        return self


def read_key_files() -> None:
    """LAB_SECRET_KEY_FILE=/vault/x stands for LAB_SECRET_KEY, and so for every key and password.
    A vault can then hand over a file, and the value never appears in the cluster's settings."""
    for name, path in list(os.environ.items()):
        if name.startswith(("LAB_", "AEROTRACE_")) and name.endswith(("_KEY_FILE", "_PASSWORD_FILE")):  # fmt: skip
            os.environ[name.removesuffix("_FILE")] = Path(path).read_text("utf-8").strip()


@lru_cache
def get_settings() -> Settings:
    read_key_files()
    return Settings()
