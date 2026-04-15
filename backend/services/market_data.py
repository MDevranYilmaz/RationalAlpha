"""
Rational Alpha — Market Data Service

Async query layer over TimescaleDB stock_prices table.
Provides: latest price, OHLCV history, daily summary.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


async def get_latest_price(session: AsyncSession, ticker: str) -> dict[str, Any] | None:
    """Fetch the most recent price row for a ticker from TimescaleDB."""
    result = await session.execute(
        text(
            """
            SELECT ticker, timestamp, open, high, low, close, volume
            FROM stock_prices
            WHERE ticker = :ticker
            ORDER BY timestamp DESC
            LIMIT 2
            """
        ),
        {"ticker": ticker},
    )
    rows = result.fetchall()
    if not rows:
        return None

    latest = rows[0]
    prev = rows[1] if len(rows) > 1 else latest

    close = float(latest[5]) if latest[5] is not None else 0.0
    prev_close = float(prev[5]) if prev[5] is not None else close
    change = close - prev_close
    change_pct = (change / prev_close * 100) if prev_close else 0.0

    return {
        "ticker": latest[0],
        "timestamp": latest[1].isoformat() if hasattr(latest[1], "isoformat") else str(latest[1]),
        "open": float(latest[2]) if latest[2] is not None else None,
        "high": float(latest[3]) if latest[3] is not None else None,
        "low": float(latest[4]) if latest[4] is not None else None,
        "price": round(close, 4),
        "close": round(close, 4),
        "volume": int(latest[6]) if latest[6] is not None else 0,
        "change": round(change, 4),
        "change_pct": round(change_pct, 4),
        "prev_close": round(prev_close, 4),
    }


async def get_price_history(
    session: AsyncSession,
    ticker: str,
    period: str = "1y",
    interval: str = "1d",
) -> list[dict[str, Any]]:
    """
    Fetch OHLCV history from TimescaleDB.

    period: '1w', '1m', '3m', '6m', '1y', '5y'
    interval: '1d', '1h' (hourly only if data exists)
    """
    period_sql: dict[str, str] = {
        "1w": "7 days",
        "1m": "30 days",
        "3m": "90 days",
        "6m": "180 days",
        "1y": "365 days",
        "5y": "1825 days",
    }
    sql_period = period_sql.get(period, "365 days")

    result = await session.execute(
        text(
            f"""
            SELECT ticker, timestamp, open, high, low, close, volume
            FROM stock_prices
            WHERE ticker = :ticker
              AND timestamp >= NOW() - INTERVAL '{sql_period}'
            ORDER BY timestamp ASC
            """
        ),
        {"ticker": ticker},
    )
    rows = result.fetchall()

    return [
        {
            "timestamp": r[1].isoformat() if hasattr(r[1], "isoformat") else str(r[1]),
            "open": float(r[2]) if r[2] is not None else None,
            "high": float(r[3]) if r[3] is not None else None,
            "low": float(r[4]) if r[4] is not None else None,
            "close": float(r[5]) if r[5] is not None else None,
            "volume": int(r[6]) if r[6] is not None else 0,
        }
        for r in rows
    ]


async def get_all_stocks_with_prices(session: AsyncSession) -> list[dict[str, Any]]:
    """
    Fetch all BIST-30 stocks with their latest price data, daily change, and indicators.
    Used for the stock screener / dashboard.
    """
    result = await session.execute(
        text(
            """
            WITH latest_prices AS (
                SELECT DISTINCT ON (ticker) ticker, close AS price, timestamp, volume
                FROM stock_prices
                WHERE timestamp >= NOW() - INTERVAL '7 days'
                ORDER BY ticker, timestamp DESC
            ),
            prev_prices AS (
                SELECT DISTINCT ON (ticker) ticker, close AS prev_close
                FROM stock_prices
                WHERE timestamp >= NOW() - INTERVAL '14 days'
                  AND timestamp < (SELECT MAX(timestamp) - INTERVAL '12 hours' FROM stock_prices)
                ORDER BY ticker, timestamp DESC
            ),
            latest_indicators AS (
                SELECT DISTINCT ON (ticker) ticker, rsi_14, macd_hist, sma_50, sma_200
                FROM technical_indicators
                ORDER BY ticker, timestamp DESC
            )
            SELECT s.ticker, s.name, s.sector, s.is_bist30,
                   lp.price, lp.timestamp AS price_time, lp.volume,
                   ((lp.price - pp.prev_close) / NULLIF(pp.prev_close, 0) * 100) AS change_pct,
                   (lp.price - pp.prev_close) AS change,
                   li.rsi_14, li.macd_hist, li.sma_50, li.sma_200
            FROM stocks s
            LEFT JOIN latest_prices lp ON lp.ticker = s.ticker
            LEFT JOIN prev_prices pp ON pp.ticker = s.ticker
            LEFT JOIN latest_indicators li ON li.ticker = s.ticker
            WHERE s.is_active = TRUE
            ORDER BY s.ticker
            """
        )
    )
    rows = result.fetchall()

    return [
        {
            "ticker": r[0],
            "name": r[1],
            "sector": r[2],
            "is_bist30": r[3],
            "price": float(r[4]) if r[4] is not None else None,
            "price_time": r[5].isoformat() if r[5] else None,
            "volume": int(r[6]) if r[6] is not None else 0,
            "change_pct": float(r[7]) if r[7] is not None else None,
            "change": float(r[8]) if r[8] is not None else None,
            "rsi_14": float(r[9]) if r[9] is not None else None,
            "macd_hist": float(r[10]) if r[10] is not None else None,
            "sma_50": float(r[11]) if r[11] is not None else None,
            "sma_200": float(r[12]) if r[12] is not None else None,
            "rational_score": (float(r[9]) - 50) / 50.0 if r[9] is not None else 0.0, # Basic mock score based on RSI for the table list
        }
        for r in rows
    ]


async def get_top_movers(
    session: AsyncSession,
    limit: int = 5,
) -> dict[str, list[dict]]:
    """
    Return top gainers and losers from the last trading session.
    Requires at least 2 price rows per ticker to compute daily change.
    """
    result = await session.execute(
        text(
            """
            WITH latest AS (
                SELECT DISTINCT ON (ticker) ticker, close, timestamp
                FROM stock_prices
                WHERE timestamp >= NOW() - INTERVAL '7 days'
                ORDER BY ticker, timestamp DESC
            ),
            prev AS (
                SELECT DISTINCT ON (ticker) ticker, close AS prev_close
                FROM stock_prices
                WHERE timestamp >= NOW() - INTERVAL '14 days'
                  AND timestamp < (SELECT MAX(timestamp) - INTERVAL '12 hours'
                                   FROM stock_prices)
                ORDER BY ticker, timestamp DESC
            )
            SELECT l.ticker, l.close, p.prev_close,
                   ((l.close - p.prev_close) / NULLIF(p.prev_close, 0) * 100) AS change_pct
            FROM latest l
            JOIN prev p ON p.ticker = l.ticker
            WHERE p.prev_close IS NOT NULL AND p.prev_close > 0
            ORDER BY change_pct DESC
            """
        )
    )
    rows = result.fetchall()

    formatted = [
        {
            "ticker": r[0],
            "price": float(r[1]) if r[1] else None,
            "prev_close": float(r[2]) if r[2] else None,
            "change_pct": round(float(r[3]), 2) if r[3] else 0.0,
        }
        for r in rows
        if r[3] is not None
    ]

    gainers = sorted(formatted, key=lambda x: x["change_pct"], reverse=True)[:limit]
    losers = sorted(formatted, key=lambda x: x["change_pct"])[:limit]

    return {"gainers": gainers, "losers": losers}
