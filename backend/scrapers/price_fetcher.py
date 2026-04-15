"""
Rational Alpha — yfinance Price Fetcher

Responsibilities:
  1. Historical seed: fetch 5-year daily OHLCV for all BIST-30 tickers
  2. Incremental update: fetch latest session data (called by Celery beat)
  3. Write to TimescaleDB stock_prices hypertable (upsert)
  4. Publish market.price_update events to Redis

Yahoo Finance BIST tickers use the ".IS" suffix, e.g., "GARAN.IS".
Data has ~15-minute delay — acceptable for MVP paper-trading.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import structlog
import yfinance as yf
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from core.events import event_bus
from models.stock import BIST_30_STOCKS

logger = structlog.get_logger(__name__)

# All tickers to fetch (BIST-30 + XU100 index for beta calculation)
TICKERS: list[str] = [s["ticker"] for s in BIST_30_STOCKS]
TICKERS_BIST30: list[str] = [s["ticker"] for s in BIST_30_STOCKS if s["is_bist30"]]


# ── Internal helpers ───────────────────────────────────────────────────────────

def _fetch_history(ticker: str, period: str = "5y", interval: str = "1d") -> pd.DataFrame:
    """
    Download OHLCV data from yfinance.
    Returns a DataFrame with columns: open, high, low, close, volume
    """
    try:
        data = yf.download(
            ticker,
            period=period,
            interval=interval,
            auto_adjust=True,
            progress=False,
        )
        if data.empty:
            logger.warning("No data returned from yfinance", ticker=ticker)
            return pd.DataFrame()

        # Flatten MultiIndex columns if present (yfinance ≥0.2.40)
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = [col[0].lower() for col in data.columns]
        else:
            data.columns = [c.lower() for c in data.columns]

        data.index = pd.to_datetime(data.index, utc=True)
        data = data[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
        return data
    except Exception as exc:
        logger.error("yfinance fetch failed", ticker=ticker, error=str(exc))
        return pd.DataFrame()


async def _upsert_prices(session: AsyncSession, ticker: str, df: pd.DataFrame) -> int:
    """Bulk upsert OHLCV rows into stock_prices hypertable. Returns row count."""
    if df.empty:
        return 0

    rows = []
    for ts, row in df.iterrows():
        rows.append(
            {
                "ticker": ticker,
                "timestamp": ts.to_pydatetime(),
                "open": float(row["open"]) if pd.notna(row.get("open")) else None,
                "high": float(row["high"]) if pd.notna(row.get("high")) else None,
                "low": float(row["low"]) if pd.notna(row.get("low")) else None,
                "close": float(row["close"]) if pd.notna(row.get("close")) else None,
                "volume": int(row["volume"]) if pd.notna(row.get("volume")) else None,
            }
        )

    upsert_sql = text(
        """
        INSERT INTO stock_prices (ticker, timestamp, open, high, low, close, volume)
        VALUES (:ticker, :timestamp, :open, :high, :low, :close, :volume)
        ON CONFLICT (ticker, timestamp) DO UPDATE SET
            open   = EXCLUDED.open,
            high   = EXCLUDED.high,
            low    = EXCLUDED.low,
            close  = EXCLUDED.close,
            volume = EXCLUDED.volume
        """
    )
    await session.execute(upsert_sql, rows)
    return len(rows)


async def _get_latest_price(ticker: str) -> dict[str, Any] | None:
    """Get the most recent available price row for a ticker from yfinance."""
    df = _fetch_history(ticker, period="5d", interval="1h")
    if df.empty:
        return None
    last = df.iloc[-1]
    prev_close = df.iloc[-2]["close"] if len(df) > 1 else last["close"]
    change = float(last["close"]) - float(prev_close)
    change_pct = (change / float(prev_close) * 100) if prev_close else 0.0
    return {
        "ticker": ticker,
        "price": round(float(last["close"]), 4),
        "change": round(change, 4),
        "change_pct": round(change_pct, 4),
        "volume": int(last["volume"]) if pd.notna(last["volume"]) else 0,
        "timestamp": df.index[-1].isoformat(),
    }


# ── Public API ─────────────────────────────────────────────────────────────────

async def seed_historical_data(session: AsyncSession, period: str = "5y") -> None:
    """
    One-time historical seeding: fetch 5 years of daily OHLCV for all BIST-30.
    Should be called once after DB initialization.
    """
    logger.info("Starting historical price seed", tickers=len(TICKERS), period=period)
    total_rows = 0

    for ticker in TICKERS:
        logger.info("Seeding historical data", ticker=ticker)
        df = await asyncio.to_thread(_fetch_history, ticker, period, "1d")
        rows = await _upsert_prices(session, ticker, df)
        total_rows += rows
        logger.info("Seeded", ticker=ticker, rows=rows)
        await asyncio.sleep(0.5)  # Respectful rate limiting

    await session.commit()
    logger.info("Historical seed complete", total_rows=total_rows)


async def update_latest_prices(session: AsyncSession) -> None:
    """
    Incremental price update: fetch latest session for all BIST-30 tickers.
    Called by Celery beat every 60 seconds during market hours.
    Publishes market.price_update events to Redis for WebSocket broadcast.
    """
    logger.debug("Fetching latest prices", tickers=len(TICKERS_BIST30))

    for ticker in TICKERS_BIST30:
        price_data = await asyncio.to_thread(_get_latest_price, ticker)
        if price_data is None:
            continue

        # Write to DB (today's row only)
        df = await asyncio.to_thread(_fetch_history, ticker, "2d", "1d")
        await _upsert_prices(session, ticker, df)

        # Publish to Redis pub/sub
        try:
            await event_bus.publish("market.price_update", price_data)
        except Exception as exc:
            logger.warning("Failed to publish price event", ticker=ticker, error=str(exc))

        # Cache latest price
        try:
            await event_bus.cache_set(
                f"price:{ticker}", price_data, ttl=settings.REDIS_CACHE_TTL
            )
        except Exception:
            pass  # Cache failure is non-critical

    await session.commit()
    logger.debug("Price update complete")


async def get_cached_price(ticker: str) -> dict[str, Any] | None:
    """Return cached latest price from Redis, or None if not cached."""
    try:
        return await event_bus.cache_get(f"price:{ticker}")
    except Exception:
        return None
