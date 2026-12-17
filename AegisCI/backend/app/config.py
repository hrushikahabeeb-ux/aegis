"""Application settings loaded from environment variables and an optional ``.env`` file.

Every value has a safe default so the service boots with zero configuration in
simulation mode. GitHub and LLM integrations activate only when their secrets
are present.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Typed runtime configuration for AegisCI."""

    model_config = SettingsConfigDict(
        env_file=(BASE_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------ app
    app_name: str = "AegisCI"
    app_env: Literal["development", "production", "test"] = "development"
    log_level: str = "INFO"
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ]
    )

    # ------------------------------------------------------------- storage
    data_dir: Path = BASE_DIR / "data"
    database_url: str | None = None
    checkpoint_db_path: Path | None = None
    run_id_start: int = 4829
    replay_buffer_size: int = 2000
    replay_runs_kept: int = 25

    # -------------------------------------------------------------- github
    github_token: str | None = None
    github_webhook_secret: str | None = None
    github_api_version: str = "2026-03-10"
    github_api_url: str = "https://api.github.com"
    github_default_repo: str | None = None
    fix_branch_prefix: str = "aegis-fix/"
    commit_marker: str = "[aegis-ci]"
    auto_merge: bool = True
    merge_method: Literal["merge", "squash", "rebase"] = "squash"
    verify_timeout_s: int = 900
    verify_poll_interval_s: int = 10
    create_issue_on_escalation: bool = False
    max_heal_attempts_per_sha: int = 1

    # ----------------------------------------------------------------- llm
    llm_provider: Literal["gemini", "openai"] = "gemini"
    gemini_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY")
    )
    gemini_model: str = "gemini-3.8-flash"
    openai_api_key: str | None = None
    openai_model: str = "gpt-5-mini"
    llm_timeout_s: float = 90.0
    llm_max_retries: int = 3
    # Gemini 3 models are tuned for the default temperature; leave unset unless needed.
    llm_temperature: float | None = None

    # ----------------------------------------------------------- guardrails
    max_log_chars: int = 24_000
    max_file_bytes: int = 200_000
    max_changed_lines: int = 60
    max_change_ratio: float = 0.5
    min_confidence: int = 55
    protected_paths: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            ".env",
            ".env.*",
            "*.pem",
            "*.key",
            "*.p12",
            ".git/*",
            ".github/CODEOWNERS",
            "CODEOWNERS",
            "**/secrets/*",
            "**/id_rsa*",
        ]
    )
    allow_workflow_patches: bool = False

    # ---------------------------------------------------------- simulation
    sim_speed: float = Field(default=1.0, gt=0.05, le=20.0)

    @field_validator("cors_origins", "protected_paths", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                import json

                return json.loads(text)
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    # ---------------------------------------------------------- derived
    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite+aiosqlite:///{(self.data_dir / 'aegisci.db').as_posix()}"

    @property
    def resolved_checkpoint_path(self) -> Path:
        return self.checkpoint_db_path or (self.data_dir / "checkpoints.sqlite")

    @property
    def github_enabled(self) -> bool:
        return bool(self.github_token)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.gemini_api_key or self.openai_api_key)

    @property
    def mode(self) -> str:
        """Human-readable operating mode reported by ``/health``."""
        if self.github_enabled and self.llm_enabled and self.github_webhook_secret:
            return "live"
        if self.github_enabled or self.llm_enabled:
            return "partial"
        return "simulation"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_checkpoint_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
