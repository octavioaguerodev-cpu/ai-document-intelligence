from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.db import Database
from app.services.llm.base import LLMProvider
from app.services.ratelimit import SlidingWindowLimiter
from app.services.storage import LocalStorage

BASE_DIR = Path(__file__).resolve().parent


@dataclass(slots=True)
class AppState:
    settings: Settings
    db: Database
    storage: LocalStorage
    provider: LLMProvider
    upload_limiter: SlidingWindowLimiter
    login_limiter: SlidingWindowLimiter

    @classmethod
    def build(
        cls, settings: Settings, *, db: Database | None = None, provider: LLMProvider | None = None
    ) -> AppState:
        from app.services.llm.factory import build_provider

        settings.ensure_directories()
        return cls(
            settings=settings,
            db=db or Database(settings.database_url),
            storage=LocalStorage(settings.storage_dir),
            provider=provider or build_provider(settings),
            upload_limiter=SlidingWindowLimiter(
                settings.upload_rate_limit, settings.upload_rate_window_seconds
            ),
            login_limiter=SlidingWindowLimiter(10, 60),
        )


TEMPLATES_DIR = BASE_DIR / "web" / "templates"
STATIC_DIR = BASE_DIR / "web" / "static"
