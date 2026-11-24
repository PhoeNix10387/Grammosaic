from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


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
    model_provider: Literal["deepseek", "paratera"] = "paratera"
    deepseek_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="DEEPSEEK_API_KEY",
        exclude=True,
        repr=False,
    )
    deepseek_model: Literal["deepseek-flash"] = "deepseek-flash"
    deepseek_base_url: str = "https://api.deepseek.com"
    standalone_web_enabled: bool = False
    deepseek_native_web: bool = False
    paratera_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="PARATERA_API_KEY",
        exclude=True,
        repr=False,
    )
    paratera_model: Literal["DeepSeek-V4.1-Flash"] = "DeepSeek-V4.1-Flash"
    paratera_base_url: str = "https://llmapi.paratera.com/v1"
    assistant_reasoning_effort: Literal["none", "high"] = "high"

    @property
    def model_native_web(self) -> bool:
        return self.model_provider == "deepseek" and self.deepseek_native_web

    @property
    def model_api_key(self) -> SecretStr | None:
        return self.deepseek_api_key if self.model_provider == "deepseek" else self.paratera_api_key

    @property
    def model_name(self) -> str:
        return self.deepseek_model if self.model_provider == "deepseek" else self.paratera_model

    @property
    def model_base_url(self) -> str:
        return (
            self.deepseek_base_url if self.model_provider == "deepseek" else self.paratera_base_url
        )

    @cached_property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        path = (self.runtime_root / "state" / "accounts.sqlite3").resolve()
        return f"sqlite+pysqlite:///{path}"

    @property
    def edge_tree(self) -> Path:
        return self.data_root / "public/edge/v2.0.0/upstream/summary.tree"

    @property
    def prepared_root(self) -> Path:
        return self.data_root / "databases/prepared"
