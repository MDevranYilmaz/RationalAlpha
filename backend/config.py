"""
Rational Alpha — Application Settings
Loaded from environment variables / .env file via Pydantic BaseSettings.
"""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ── Application ────────────────────────────────────────────────────────────
    APP_NAME: str = "Rational Alpha"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    API_PREFIX: str = "/api/v1"

    # ── Database ───────────────────────────────────────────────────────────────
    DATABASE_URL: str = "postgresql+asyncpg://ra_user:password@localhost:5432/rational_alpha"
    SYNC_DATABASE_URL: str = "postgresql+psycopg2://ra_user:password@localhost:5432/rational_alpha"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    # ── Redis ──────────────────────────────────────────────────────────────────
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_CACHE_TTL: int = 300  # seconds

    # ── Security ───────────────────────────────────────────────────────────────
    SECRET_KEY: str = "change_me_in_production_32_chars_minimum"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # ── CORS ───────────────────────────────────────────────────────────────────
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # ── Paper Trading ──────────────────────────────────────────────────────────
    DEFAULT_VIRTUAL_CAPITAL: float = 1_000_000.00  # 1 million TRY
    COMMISSION_RATE: float = 0.00188               # 0.188%
    BSMV_RATE: float = 0.05                        # 5% on commission

    # ── Market Data ────────────────────────────────────────────────────────────
    MARKET_OPEN_HOUR: int = 9
    MARKET_OPEN_MINUTE: int = 30
    MARKET_CLOSE_HOUR: int = 18
    MARKET_CLOSE_MINUTE: int = 10
    MARKET_TIMEZONE: str = "Europe/Istanbul"
    PRICE_FETCH_INTERVAL_SECONDS: int = 60         # During market hours
    KAP_POLL_INTERVAL_SECONDS: int = 30            # During market hours
    KAP_POLL_INTERVAL_OFF_HOURS: int = 300         # 5 minutes off-hours

    # ── Rate Limiting ──────────────────────────────────────────────────────────
    RATE_LIMIT_PER_MINUTE: int = 100
    ORDER_RATE_LIMIT_PER_MINUTE: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
