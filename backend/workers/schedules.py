"""
Rational Alpha — Celery Beat Schedule

Market hours: 09:30–18:10 TRT (UTC+3) → 06:30–15:10 UTC
Price fetch: every 60s during market hours, every 5min off-hours
KAP poll: every 30s during market hours
News: every 5 minutes always
Technical indicators: every 5 minutes (after price updates)
Continuous Aggregate refresh: every 5 minutes (before indicators)
Fractional differentiation: every 15 minutes (after indicators)
"""

from celery.schedules import crontab

# Runs every 1 minute (Celery handles the market-hours check inside the task)
BEAT_SCHEDULE = {
    # ── Price data ────────────────────────────────────────────────────────────
    "fetch-prices-every-minute": {
        "task": "workers.tasks.task_fetch_prices",
        "schedule": 60.0,  # every 60 seconds
        "options": {"queue": "market_data"},
    },
    # ── KAP watcher ──────────────────────────────────────────────────────────
    "poll-kap-every-30s": {
        "task": "workers.tasks.task_poll_kap",
        "schedule": 30.0,
        "options": {"queue": "scrapers"},
    },
    # ── News RSS ──────────────────────────────────────────────────────────────
    "scrape-news-every-5min": {
        "task": "workers.tasks.task_scrape_news",
        "schedule": 300.0,
        "options": {"queue": "scrapers"},
    },
    # ── Continuous Aggregate refresh (runs BEFORE indicators) ─────────────────
    # Materialises candles_1m → features_5m → features_1h → features_daily.
    # Must execute before task_compute_indicators to ensure views are current.
    "refresh-feature-cascade-every-5min": {
        "task": "workers.tasks.task_refresh_feature_cascade",
        "schedule": 300.0,
        "options": {"queue": "analytics"},
    },
    # ── Technical indicators ──────────────────────────────────────────────────
    "compute-indicators-every-5min": {
        "task": "workers.tasks.task_compute_indicators",
        "schedule": 300.0,
        "options": {"queue": "analytics"},
    },
    # ── Fractional differentiation ────────────────────────────────────────────
    # Runs every 15 min — after indicators are computed.
    # Updates fd_close, fd_obv, fd_macd_hist in technical_indicators and
    # refreshes StreamingFracDiff buffers in Redis for real-time inference.
    "compute-frac-diff-every-15min": {
        "task": "workers.tasks.task_compute_frac_diff",
        "schedule": 900.0,
        "options": {"queue": "analytics"},
    },
    # ── Weekly XGBoost Retraining ─────────────────────────────────────────────
    # Runs Walk-Forward CV over full historical feature matrices, updating the
    # serialized model and Redis `d_cache` parameters based on shifting regimes.
    "retrain-xgboost-weekly": {
        "task": "workers.tasks.task_retrain_xgboost",
        "schedule": crontab(day_of_week="saturday", hour=2, minute=0),
        "options": {"queue": "analytics"},
    },
}
