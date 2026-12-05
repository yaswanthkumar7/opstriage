"""Application configuration loaded from environment variables."""

from dataclasses import dataclass
import os


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Runtime settings for OpsTriage."""

    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./opstriage.db")
    webhook_url: str = os.getenv("WEBHOOK_URL", "").strip()
    sla_high_hours: int = _get_int("SLA_HIGH_HOURS", 4)
    sla_medium_hours: int = _get_int("SLA_MEDIUM_HOURS", 24)
    sla_low_hours: int = _get_int("SLA_LOW_HOURS", 72)


settings = Settings()
