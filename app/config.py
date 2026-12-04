from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration, loaded from ``DI_*`` environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="DI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI Document Intelligence"
    environment: str = "development"
    debug: bool = False

    # Persistence
    database_url: str = "sqlite:///./data/app.db"
    storage_dir: Path = Path("data/storage")
    # Convenience for the MVP/demo. In production set DI_AUTO_CREATE_SCHEMA=false
    # and run ``alembic upgrade head``.
    auto_create_schema: bool = True

    # Upload / parsing limits. These are the first line of defence against
    # resource exhaustion; the PDF parser is additionally run with page limits.
    max_upload_bytes: int = 10 * 1024 * 1024
    max_pages: int = 20
    max_text_chars: int = 24_000
    min_text_chars: int = 80
    allowed_mime_types: tuple[str, ...] = ("application/pdf",)

    # LLM provider
    llm_provider: str = "mock"
    llm_model: str = "mock-rules-v1"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str | None = None
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 2
    llm_retry_backoff_seconds: float = 1.5
    llm_temperature: float = 0.0
    llm_cost_input_per_1k: Decimal = Decimal("0")
    llm_cost_output_per_1k: Decimal = Decimal("0")
    # Storing the raw model response helps debugging and audits. It contains the
    # same sensitive data as the source document, so retention must match.
    store_raw_response: bool = True

    # Deterministic validation
    total_tolerance: Decimal = Decimal("0.01")
    line_tolerance: Decimal = Decimal("0.01")
    low_confidence_threshold: float = 0.55
    block_on_invalid_tax_id: bool = False

    # Where the evaluation script leaves its report, surfaced by /metrics
    eval_report_path: Path = Path("eval/report.json")
    # Built Quasar SPA. Served at /app when the directory exists.
    spa_dir: Path = Path("frontend/dist")
    # Free hosts usually have an ephemeral disk. When the database is empty,
    # create a few synthetic documents so the demo is useful after a restart.
    seed_demo_on_start: bool = False

    # Security
    secret_key: str = "dev-only-insecure-secret-change-me"
    signed_url_ttl_seconds: int = 900
    reviewer_name: str = "demo-reviewer"
    auth_token: str | None = None

    # Rate limiting (in-process, per client; see docs/DECISIONS.md)
    upload_rate_limit: int = 30
    upload_rate_window_seconds: int = 60

    @field_validator("total_tolerance", "line_tolerance", mode="before")
    @classmethod
    def _parse_decimal(cls, value: object) -> object:
        return Decimal(str(value)) if value is not None and not isinstance(value, Decimal) else value

    @field_validator("allowed_mime_types", mode="before")
    @classmethod
    def _split_mime_types(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(part.strip() for part in value.split(",") if part.strip())
        return value

    @property
    def mock_mode(self) -> bool:
        return self.llm_provider == "mock"

    def ensure_directories(self) -> None:
        """Create the directories the app writes to. Idempotent."""
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite"):
            # sqlite:///./data/app.db -> ./data
            raw = self.database_url.split("///", 1)[-1]
            if raw and raw != ":memory:":
                Path(raw).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
