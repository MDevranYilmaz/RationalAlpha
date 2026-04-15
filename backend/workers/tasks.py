"""
Rational Alpha — Celery Tasks

All task functions bridge Celery's sync context into async code
using asyncio.run() wrappers. Each task creates its own DB session.

Queues:
  market_data   — price fetching (high priority)
  scrapers      — KAP watcher, news RSS
  analytics     — indicator computation, Rational Score updates
  nlp           — sentiment inference
"""

from __future__ import annotations

import asyncio
import structlog

from workers.celery_app import celery_app

logger = structlog.get_logger(__name__)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _get_sync_session():
    """Create a synchronous SQLAlchemy session for Celery tasks."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from config import settings

    engine = create_engine(settings.SYNC_DATABASE_URL, pool_pre_ping=True)
    Session = sessionmaker(bind=engine)
    return Session()


# ── Price Fetch Task ───────────────────────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.task_fetch_prices",
    queue="market_data",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
)
def task_fetch_prices(self):
    """
    Fetch latest BIST-30 prices from yfinance and write to TimescaleDB.
    Publishes market.price_update events via Redis.
    """
    async def _run():
        from core.database import AsyncSessionLocal
        from scrapers.price_fetcher import update_latest_prices
        from core.events import event_bus

        await event_bus.connect()
        async with AsyncSessionLocal() as session:
            await update_latest_prices(session)
        await event_bus.disconnect()

    try:
        asyncio.run(_run())
        logger.debug("task_fetch_prices completed")
    except Exception as exc:
        logger.error("task_fetch_prices failed", error=str(exc))
        raise self.retry(exc=exc)


# ── KAP Poll Task ──────────────────────────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.task_poll_kap",
    queue="scrapers",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def task_poll_kap(self):
    """Poll KAP for new disclosures and publish events."""
    async def _run():
        from scrapers.kap_watcher import poll_once
        from core.events import event_bus

        await event_bus.connect()
        new_items = await poll_once()
        await event_bus.disconnect()
        return len(new_items)

    try:
        count = asyncio.run(_run())
        if count:
            logger.info("KAP poll: new disclosures", count=count)
    except Exception as exc:
        logger.error("task_poll_kap failed", error=str(exc))
        raise self.retry(exc=exc)


# ── News Scrape Task ───────────────────────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.task_scrape_news",
    queue="scrapers",
    bind=True,
    max_retries=2,
    default_retry_delay=120,
)
def task_scrape_news(self):
    """Scrape all RSS feeds and publish news.new_article events."""
    async def _run():
        from scrapers.news_scraper import scrape_all_feeds
        from core.events import event_bus

        await event_bus.connect()
        articles = await scrape_all_feeds()
        await event_bus.disconnect()
        return len(articles)

    try:
        count = asyncio.run(_run())
        logger.debug("task_scrape_news complete", new_articles=count)
    except Exception as exc:
        logger.error("task_scrape_news failed", error=str(exc))
        raise self.retry(exc=exc)


# ── Process Disclosure / NLP Task ─────────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.task_process_disclosure",
    queue="nlp",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
)
def task_process_disclosure(self, payload: dict):
    """
    Run NLP sentiment analysis on a single disclosure/article.
    Stores enriched result in PostgreSQL.
    Publishes analysis.sentiment_complete event.
    """
    async def _run():
        from core.database import AsyncSessionLocal
        from core.events import event_bus
        from nlp.sentiment import analyze
        from nlp.entity_matcher import match_entities
        from sqlalchemy import text

        await event_bus.connect()

        text_content = f"{payload.get('title', '')} {payload.get('body', '')}".strip()
        sentiment_result = analyze(text_content)
        matched = match_entities(text_content)

        async with AsyncSessionLocal() as session:
            # Upsert disclosure
            result = await session.execute(
                text(
                    """
                    INSERT INTO disclosures (source, title, body, url, published_at,
                                            sentiment_score, sentiment_label)
                    VALUES (:source, :title, :body, :url, :published_at,
                            :sentiment_score, :sentiment_label)
                    ON CONFLICT (source, url) DO UPDATE SET
                        sentiment_score = EXCLUDED.sentiment_score,
                        sentiment_label = EXCLUDED.sentiment_label
                    RETURNING id
                    """
                ),
                {
                    "source": payload.get("source", "UNKNOWN"),
                    "title": payload.get("title", "")[:500],
                    "body": payload.get("body", "")[:5000],
                    "url": payload.get("url", ""),
                    "published_at": payload.get("published_at"),
                    "sentiment_score": sentiment_result.score,
                    "sentiment_label": sentiment_result.label,
                },
            )
            disclosure_id = result.scalar()

            # Insert ticker mappings
            for ticker, confidence in matched:
                await session.execute(
                    text(
                        """
                        INSERT INTO disclosure_stocks (disclosure_id, ticker, confidence)
                        VALUES (:disclosure_id, :ticker, :confidence)
                        ON CONFLICT (disclosure_id, ticker) DO NOTHING
                        """
                    ),
                    {"disclosure_id": disclosure_id, "ticker": ticker, "confidence": confidence},
                )
            await session.commit()

        # Publish sentiment complete event for each matched ticker
        for ticker, confidence in matched:
            await event_bus.publish(
                "analysis.sentiment_complete",
                {
                    "ticker": ticker,
                    "sentiment": sentiment_result.label,
                    "score": sentiment_result.score,
                    "source_id": disclosure_id,
                    "source": payload.get("source"),
                    "title": payload.get("title", "")[:120],
                    "confidence": confidence,
                },
            )

        await event_bus.disconnect()

    try:
        asyncio.run(_run())
    except Exception as exc:
        logger.error("task_process_disclosure failed", error=str(exc), payload=payload)
        raise self.retry(exc=exc)


# ── Compute Technical Indicators Task ─────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.task_compute_indicators",
    queue="analytics",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def task_compute_indicators(self):
    """
    Compute and store technical indicators for all BIST-30 tickers.
    Called every 5 minutes.
    """
    async def _run():
        from core.database import AsyncSessionLocal
        from services.technical_analysis import compute_and_store_indicators
        from models.stock import BIST_30_STOCKS

        tickers = [s["ticker"] for s in BIST_30_STOCKS if s["is_bist30"]]
        async with AsyncSessionLocal() as session:
            for ticker in tickers:
                try:
                    await compute_and_store_indicators(session, ticker)
                except Exception as exc:
                    logger.warning(
                        "Indicator computation failed", ticker=ticker, error=str(exc)
                    )
            await session.commit()

    try:
        asyncio.run(_run())
        logger.debug("task_compute_indicators complete")
    except Exception as exc:
        logger.error("task_compute_indicators failed", error=str(exc))
        raise self.retry(exc=exc)


# ── Fractional Differentiation Task ───────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.task_compute_frac_diff",
    queue="analytics",
    bind=True,
    max_retries=2,
    default_retry_delay=120,
)
def task_compute_frac_diff(self):
    """
    Compute fractionally differentiated stationary features for all BIST-30
    tickers and persist fd_close, fd_obv, fd_macd_hist to technical_indicators.

    Also seeds / updates StreamingFracDiff state in Redis so the real-time
    WebSocket handler can transform new ticks instantly.

    Workflow per ticker:
      1. Fetch last 500 technical_indicator rows (chronological).
      2. Load cached d* values from Redis (prevents ADF leakage on re-runs).
      3. Run build_stationary_feature_matrix() — strictly causal.
      4. UPSERT fd_* columns into technical_indicators.
      5. Serialise StreamingFracDiff state to Redis (7-day TTL).
      6. Save updated d* cache back to Redis.

    Schedule: every 15 minutes (after task_compute_indicators).
    """
    import json
    import redis as _redis

    async def _run():
        from core.database import AsyncSessionLocal
        from models.stock import BIST_30_STOCKS
        from services.frac_diff import (
            build_stationary_feature_matrix,
            StreamingFracDiff,
            INDICATOR_STRATEGY,
        )
        from config import settings
        from sqlalchemy import text

        # Synchronous Redis client (fine for short TTL ops from Celery)
        r = _redis.from_url(settings.REDIS_URL, decode_responses=True)
        D_CACHE_TTL = 86400 * 7  # 7 days

        def _get_d_cache(ticker: str) -> dict:
            raw = r.get(f"fd:d_cache:{ticker}")
            return json.loads(raw) if raw else {}

        def _set_d_cache(ticker: str, cache: dict) -> None:
            r.setex(f"fd:d_cache:{ticker}", D_CACHE_TTL, json.dumps(cache))

        tickers = [s["ticker"] for s in BIST_30_STOCKS if s["is_bist30"]]

        async with AsyncSessionLocal() as session:
            for ticker in tickers:
                try:
                    # ── 1. Fetch indicator history ────────────────────────────
                    rows = await session.execute(
                        text("""
                            SELECT timestamp, close, rsi_14, macd, macd_hist,
                                   sma_50, sma_200, bb_pct_b, bb_bandwidth,
                                   obv, atr_pct
                            FROM technical_indicators
                            WHERE ticker = :ticker
                            ORDER BY timestamp ASC
                            LIMIT 500
                        """),
                        {"ticker": ticker},
                    )
                    raw_rows = rows.fetchall()
                    if len(raw_rows) < 50:
                        logger.debug("frac_diff.skip", ticker=ticker, rows=len(raw_rows))
                        continue

                    import pandas as pd
                    df = pd.DataFrame(
                        raw_rows,
                        columns=["timestamp", "close", "rsi_14", "macd", "macd_hist",
                                 "sma_50", "sma_200", "bb_pct_b", "bb_bandwidth",
                                 "obv", "atr_pct"],
                    ).set_index("timestamp")
                    df.index = pd.to_datetime(df.index, utc=True)
                    for col in df.columns:
                        df[col] = pd.to_numeric(df[col], errors="coerce")

                    # ── 2. Load cached d* ─────────────────────────────────────
                    d_cache = _get_d_cache(ticker)

                    # ── 3. Run fractional differentiation ─────────────────────
                    fd_df, new_d_cache, adf_results = build_stationary_feature_matrix(
                        df, ticker, d_cache=d_cache
                    )

                    # ── 4. Persist fd_* columns ───────────────────────────────
                    required = {"fd_close", "fd_obv", "fd_macd_hist"}
                    available = required & set(fd_df.columns)
                    if available:
                        fd_clean = fd_df.dropna(subset=list(available), how="all")
                        for ts, row in fd_clean.iterrows():
                            update_vals: dict = {"ticker": ticker, "ts": ts}
                            set_parts: list[str] = []
                            for col in ["fd_close", "fd_obv", "fd_macd_hist"]:
                                if col in fd_df.columns and not pd.isna(row.get(col)):
                                    set_parts.append(f"{col} = :{col}")
                                    update_vals[col] = float(row[col])
                            if set_parts:
                                await session.execute(
                                    text(f"""
                                        UPDATE technical_indicators
                                        SET {', '.join(set_parts)}
                                        WHERE ticker = :ticker
                                          AND timestamp = :ts
                                    """),
                                    update_vals,
                                )

                    # ── 5. Update streaming state in Redis ────────────────────
                    for col, (stype, _, _) in INDICATOR_STRATEGY.items():
                        if col not in df.columns or col not in new_d_cache:
                            continue
                        try:
                            sfd = StreamingFracDiff.from_historical(
                                df[col],
                                col,
                                series_type=stype,
                                d_override=new_d_cache[col],
                            )
                            r.setex(
                                f"fd:stream:{ticker}:{col}",
                                D_CACHE_TTL,
                                json.dumps(sfd.get_state()),
                            )
                        except Exception as exc:
                            logger.debug(
                                "frac_diff.stream_update_failed",
                                ticker=ticker, column=col, error=str(exc),
                            )

                    # ── 6. Persist d* cache ───────────────────────────────────
                    _set_d_cache(ticker, new_d_cache)

                    logger.info(
                        "frac_diff.ticker_complete",
                        ticker=ticker,
                        d_values={k: round(v, 4) for k, v in new_d_cache.items()},
                    )

                except Exception as exc:
                    logger.warning("frac_diff.ticker_failed", ticker=ticker, error=str(exc))

            await session.commit()

    try:
        asyncio.run(_run())
        logger.info("task_compute_frac_diff complete")
    except Exception as exc:
        logger.error("task_compute_frac_diff failed", error=str(exc))
        raise self.retry(exc=exc)


# ── Continuous Aggregate Refresh Task ─────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.task_refresh_feature_cascade",
    queue="analytics",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def task_refresh_feature_cascade(self):
    """
    Call the TimescaleDB `refresh_feature_cascade` stored procedure to
    materialise the latest data across all 4 Continuous Aggregate levels:
      candles_1m → features_5m → features_1h → features_daily

    Schedule: every 5 minutes — runs just before task_compute_indicators
    so that the technical analysis worker sees fresh aggregated data.
    """
    async def _run():
        from core.database import AsyncSessionLocal
        from sqlalchemy import text

        async with AsyncSessionLocal() as session:
            await session.execute(text("CALL refresh_feature_cascade()"))
            await session.commit()

    try:
        asyncio.run(_run())
        logger.debug("task_refresh_feature_cascade complete")
    except Exception as exc:
        logger.error("task_refresh_feature_cascade failed", error=str(exc))
        raise self.retry(exc=exc)


# ── Initial Seeding Task ───────────────────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.seed_initial_data",
    queue="market_data",
    bind=True,
    max_retries=1,
)
def seed_initial_data(self):
    """
    Initial seeding: Fetch 5 years of history for all BIST-30 tickers.
    Should be run once after first startup.
    """
    async def _run():
        from core.database import AsyncSessionLocal
        from scrapers.price_fetcher import seed_historical_data
        from core.events import event_bus

        await event_bus.connect()
        async with AsyncSessionLocal() as session:
            await seed_historical_data(session)
        await event_bus.disconnect()

    try:
        asyncio.run(_run())
        logger.info("Initial seeding complete")
    except Exception as exc:
        logger.error("Initial seeding failed", error=str(exc))
        raise self.retry(exc=exc)


# ── Retrain XGBoost Pipeline Task ──────────────────────────────────────────────

@celery_app.task(
    name="workers.tasks.task_retrain_xgboost",
    queue="analytics",
    bind=True,
    max_retries=1,
)
def task_retrain_xgboost(self):
    """
    Weekly XGBoost Retraining pipeline.
    Re-fits the walk-forward model on up to 5 years of history, 
    and updates the active `d*` parameter cache inside Redis.
    """
    def _run_subprocess():
        import subprocess
        # Run it as a distinct subprocess since it natively uses asyncio and 
        # spans intense CPU routines.
        import sys
        import os
        script_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "services", "xgboost_trainer.py")
        result = subprocess.run([sys.executable, script_path], capture_output=True, text=True)
        if result.returncode != 0:
            logger.error("XGBoost Retraining failed", output=result.stderr)
            raise RuntimeError(f"XGBoost Retraining Failed: {result.stderr}")
        logger.info("XGBoost Retraining successfully ran out-of-process.", output=result.stdout)
            
    try:
        # No asyncio here wrapper needed since it launches a subprocess
        _run_subprocess()
        logger.info("task_retrain_xgboost complete")
    except Exception as exc:
        logger.error("task_retrain_xgboost failed", error=str(exc))
        raise self.retry(exc=exc)
