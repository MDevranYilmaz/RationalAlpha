"""
Rational Alpha — Historical Technical Indicators Backfill

This script vectorizes the computation of all technical analysis and extended ML
features over the 5-year historical `stock_prices` dataset and populates the
`technical_indicators` table.

This is required because the real-time Celery worker (`task_compute_indicators`)
only processes the latest tick. To train an ML model, we need the full history.

Run via docker:
docker exec ra_worker python scripts/backfill_indicators.py
"""

import sys
import os

# Add backend to path so imports work
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import numpy as np
import pandas as pd
from sqlalchemy import text

# Import the core analysis functions (they natively support Series operations)
from services.technical_analysis import (
    calc_rsi, calc_macd, calc_bollinger_bands,
    calc_sma, calc_atr, calc_obv
)
from models.stock import BIST_30_STOCKS
from core.database import AsyncSessionLocal
import structlog

logger = structlog.get_logger(__name__)


async def backfill_ticker(session, ticker: str):
    logger.info(f"Fetching history for {ticker}...")
    
    # 1. Fetch entire price history
    result = await session.execute(
        text("""
            SELECT timestamp, open, high, low, close, volume
            FROM stock_prices
            WHERE ticker = :ticker
            ORDER BY timestamp ASC
        """),
        {"ticker": ticker}
    )
    rows = result.fetchall()
    if len(rows) < 30:
        logger.warning(f"Not enough data for {ticker}. Skipping.")
        return

    # Load into DataFrame
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)

    # 2. Vectorized Computations via standard TA library rules
    logger.info(f"Computing valid indicators for {ticker} across {len(df)} rows...")
    
    close = df["close"]
    high = df["high"]
    low = df["low"]
    volume = df["volume"]

    # Base indicators
    df["rsi_14"] = calc_rsi(close)
    df["macd"], df["macd_signal"], df["macd_hist"] = calc_macd(close)
    df["bb_upper"], df["bb_middle"], df["bb_lower"] = calc_bollinger_bands(close)
    df["sma_50"] = calc_sma(close, 50)
    df["sma_200"] = calc_sma(close, 200)
    df["atr_14"] = calc_atr(high, low, close)
    df["obv"] = calc_obv(close, volume)

    # Extended ML Features
    # BB Bandwidth
    df["bb_bandwidth"] = np.where(
        df["bb_middle"] != 0, 
        (df["bb_upper"] - df["bb_lower"]) / df["bb_middle"], 
        np.nan
    )
    
    # BB %B
    band_range = df["bb_upper"] - df["bb_lower"]
    df["bb_pct_b"] = np.where(
        band_range != 0, 
        (close - df["bb_lower"]) / band_range, 
        np.nan
    )
    
    # ATR %
    df["atr_pct"] = np.where(
        close != 0, 
        (df["atr_14"] / close) * 100.0, 
        np.nan
    )
    
    # Vol Ratio 20
    vol_series = volume.replace(0, np.nan)
    avg_vol_20 = vol_series.rolling(window=20).mean()
    df["vol_ratio_20"] = np.where(
        avg_vol_20 > 0, 
        volume / avg_vol_20, 
        np.nan
    )
    
    # Slopes
    df["rsi_slope"] = df["rsi_14"].diff(1)
    df["macd_hist_slope"] = df["macd_hist"].diff(1)

    # Replace nan with None for precise SQL insertion compatibility
    df = df.replace({np.nan: None})

    # Prepare for bulk insert/upsert
    records = []
    for ts, row in df.iterrows():
        # Minimum row validity: if we don't even have an RSI yet (first 14 days), skip it.
        # Actually it's fine to insert NULLs, Timescale handles it.
        records.append({
            "ticker": ticker,
            "timestamp": ts.to_pydatetime(),
            "rsi_14": row["rsi_14"],
            "macd": row["macd"],
            "macd_signal": row["macd_signal"],
            "macd_hist": row["macd_hist"],
            "sma_50": row["sma_50"],
            "sma_200": row["sma_200"],
            "bb_upper": row["bb_upper"],
            "bb_middle": row["bb_middle"],
            "bb_lower": row["bb_lower"],
            "atr_14": row["atr_14"],
            "obv": row["obv"],
            "bb_bandwidth": row["bb_bandwidth"],
            "bb_pct_b": row["bb_pct_b"],
            "atr_pct": row["atr_pct"],
            "vol_ratio_20": row["vol_ratio_20"],
            "rsi_slope": row["rsi_slope"],
            "macd_hist_slope": row["macd_hist_slope"]
        })

    # Upsert in chunks to be mindful of connection limits
    chunk_size = 500
    upsert_sql = text("""
        INSERT INTO technical_indicators
            (ticker, timestamp, rsi_14, macd, macd_signal, macd_hist,
             sma_50, sma_200, bb_upper, bb_middle, bb_lower, atr_14, obv,
             bb_bandwidth, bb_pct_b, atr_pct, vol_ratio_20,
             rsi_slope, macd_hist_slope)
        VALUES
            (:ticker, :timestamp, :rsi_14, :macd, :macd_signal, :macd_hist,
             :sma_50, :sma_200, :bb_upper, :bb_middle, :bb_lower, :atr_14, :obv,
             :bb_bandwidth, :bb_pct_b, :atr_pct, :vol_ratio_20,
             :rsi_slope, :macd_hist_slope)
        ON CONFLICT (ticker, timestamp) DO UPDATE SET
            rsi_14 = EXCLUDED.rsi_14,
            macd = EXCLUDED.macd,
            macd_signal = EXCLUDED.macd_signal,
            macd_hist = EXCLUDED.macd_hist,
            sma_50 = EXCLUDED.sma_50,
            sma_200 = EXCLUDED.sma_200,
            bb_upper = EXCLUDED.bb_upper,
            bb_middle = EXCLUDED.bb_middle,
            bb_lower = EXCLUDED.bb_lower,
            atr_14 = EXCLUDED.atr_14,
            obv = EXCLUDED.obv,
            bb_bandwidth = EXCLUDED.bb_bandwidth,
            bb_pct_b = EXCLUDED.bb_pct_b,
            atr_pct = EXCLUDED.atr_pct,
            vol_ratio_20 = EXCLUDED.vol_ratio_20,
            rsi_slope = EXCLUDED.rsi_slope,
            macd_hist_slope = EXCLUDED.macd_hist_slope
    """)

    for i in range(0, len(records), chunk_size):
        await session.execute(upsert_sql, records[i:i + chunk_size])
    
    await session.commit()
    logger.info(f"Successfully backfilled {len(records)} indicator rows for {ticker}")


async def main():
    tickers = [s["ticker"] for s in BIST_30_STOCKS if s["is_bist30"]]
    
    logger.info(f"Starting vectorised backfill for {len(tickers)} tickers...")
    
    async with AsyncSessionLocal() as session:
        for ticker in tickers:
            await backfill_ticker(session, ticker)
            
    logger.info("Backfill completely finished.")


if __name__ == "__main__":
    asyncio.run(main())
