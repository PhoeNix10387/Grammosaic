from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def variable_search_root(config) -> Path:
    return getattr(config, "variable_search_root", None) or (
        config.runtime_root / "data/foundation-search"
    )


class ResourceConfig(BaseSettings):
    """Paths and settings for independent scientific and account services."""

    model_config = SettingsConfigDict(
        env_prefix="GRAMMOSAIC_",
        env_file=".env",
        extra="ignore",
        frozen=True,
        populate_by_name=True,
    )

    environment: Literal["development", "test", "production"] = "development"
    cli_scope: Literal["development", "test", "production"] | None = None
    cli_tool_exchange: Literal["stepped", "native"] = "stepped"
    runtime_root: Path = PROJECT_ROOT / "runtime"
    data_root: Path = PROJECT_ROOT / "data"
    research_data_root: Path = PROJECT_ROOT.parent / "research-data"
    literature_root: Path = PROJECT_ROOT.parent / "research-literature" / "library"
    variable_search_root: Path | None = None
    models_root: Path = PROJECT_ROOT.parent / "model-assets" / "huggingface" / "hub"
    session_lifetime_hours: int = Field(default=72, ge=1, le=720)
    registration_invite_code: SecretStr | None = Field(default=None, exclude=True, repr=False)
    extra_browser_origins: tuple[str, ...] = ()
    database_url_override: str | None = None
    web_provider: Literal["codex", "disabled"] = "codex"
    calculation_slots: int = Field(default=4, ge=1, le=32)

    @property
    def web_available(self) -> bool:
        return self.web_provider == "codex"

    @property
    def codex_home(self) -> Path:
        return self.runtime_root.resolve() / "cli-state" / (self.cli_scope or self.environment)

    @property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        path = (self.runtime_root / "state" / "accounts.sqlite3").resolve()
        return f"sqlite+pysqlite:///{path}"
