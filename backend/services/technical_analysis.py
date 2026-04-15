"""
Rational Alpha — Technical Analysis Service

Computes and stores technical indicators for BIST stocks.
All calculations use pandas/numpy on OHLCV data fetched from TimescaleDB.

Indicators: RSI(14), MACD(12,26,9), Bollinger Bands(20,2σ),
            SMA(50), SMA(200), ATR(14), OBV

Each indicator also returns a normalized signal in [-1, +1]:
  +1.0 = strongest bullish signal
  -1.0 = strongest bearish signal
   0.0 = neutral
"""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


# ── Data Fetching ──────────────────────────────────────────────────────────────

async def fetch_ohlcv(
    session: AsyncSession,
    ticker: str,
    limit: int = 300,
) -> pd.DataFrame:
    """
    Fetch recent OHLCV data from TimescaleDB for indicator computation.
    Returns DataFrame indexed by timestamp with columns: open, high, low, close, volume
    """
    result = await session.execute(
        text(
            """
            SELECT timestamp, open, high, low, close, volume
            FROM stock_prices
            WHERE ticker = :ticker
            ORDER BY timestamp DESC
            LIMIT :limit
            """
        ),
        {"ticker": ticker, "limit": limit},
    )
    rows = result.fetchall()
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()
    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
    return df


# ── Indicator Calculations ─────────────────────────────────────────────────────

def calc_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def calc_macd(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """MACD line, signal line, histogram."""
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def calc_bollinger_bands(
    close: pd.Series,
    period: int = 20,
    std_dev: float = 2.0,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Upper, Middle (SMA), Lower Bollinger Bands."""
    middle = close.rolling(window=period).mean()
    std = close.rolling(window=period).std()
    upper = middle + std_dev * std
    lower = middle - std_dev * std
    return upper, middle, lower


def calc_sma(close: pd.Series, period: int) -> pd.Series:
    """Simple Moving Average."""
    return close.rolling(window=period).mean()


def calc_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average True Range."""
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(com=period - 1, min_periods=period).mean()


def calc_obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    """On-Balance Volume."""
    direction = np.sign(close.diff()).fillna(0)
    return (direction * volume).cumsum()


# ── Signal Normalizers ─────────────────────────────────────────────────────────

def rsi_signal(rsi: float) -> float:
    """RSI → signal. Oversold=+1, Overbought=-1, Midzone=0."""
    if rsi is None or np.isnan(rsi):
        return 0.0
    if rsi <= 30:
        return (30 - rsi) / 30  # 0 to +1
    if rsi >= 70:
        return (70 - rsi) / 30  # 0 to -1
    return 0.0


def macd_signal_score(macd: float, signal: float, hist: float) -> float:
    """
    MACD signal: bullish if MACD > signal (histogram positive), bearish if neg.
    Normalized by 0.1 scaling — clamped to [-1, +1].
    """
    if any(v is None or np.isnan(v) for v in [macd, signal, hist]):
        return 0.0
    raw = hist / (abs(macd) + 1e-9)
    return max(-1.0, min(1.0, raw))


def bollinger_signal(close: float, upper: float, lower: float, middle: float) -> float:
    """
    Bollinger Band signal: near lower band = bullish, near upper = bearish.
    """
    if any(v is None or np.isnan(v) for v in [close, upper, lower, middle]):
        return 0.0
    band_width = upper - lower
    if band_width == 0:
        return 0.0
    pos = (close - middle) / (band_width / 2)  # -1 = at lower, +1 = at upper
    return max(-1.0, min(1.0, -pos))  # invert: below middle = bullish


def sma_crossover_signal(sma_50: float, sma_200: float) -> float:
    """Golden cross (+1) or death cross (-1)."""
    if any(v is None or np.isnan(v) for v in [sma_50, sma_200]):
        return 0.0
    return 0.5 if sma_50 > sma_200 else -0.5


# ── Aggregated Technical Signal ────────────────────────────────────────────────

def compute_technical_signal(indicators: dict) -> float:
    """
    Weighted composite signal from all indicators. Returns [-1, +1].
    """
    weights = {
        "rsi": 0.25,
        "macd": 0.30,
        "bollinger": 0.25,
        "sma_cross": 0.20,
    }
    signals = {
        "rsi": rsi_signal(indicators.get("rsi_14", float("nan"))),
        "macd": macd_signal_score(
            indicators.get("macd", float("nan")),
            indicators.get("macd_signal", float("nan")),
            indicators.get("macd_hist", float("nan")),
        ),
        "bollinger": bollinger_signal(
            indicators.get("close", float("nan")),
            indicators.get("bb_upper", float("nan")),
            indicators.get("bb_lower", float("nan")),
            indicators.get("bb_middle", float("nan")),
        ),
        "sma_cross": sma_crossover_signal(
            indicators.get("sma_50", float("nan")),
            indicators.get("sma_200", float("nan")),
        ),
    }
    total = sum(weights[k] * signals[k] for k in weights)
    return round(max(-1.0, min(1.0, total)), 4)


# ── Compute & Store ────────────────────────────────────────────────────────────

async def compute_and_store_indicators(session: AsyncSession, ticker: str) -> dict | None:
    """
    Compute all indicators for the latest available data and upsert into DB.
    Returns the computed indicator dict or None if insufficient data.

    Extended ML features computed here (same pass, no extra DB round-trip):
      bb_bandwidth  — (upper - lower) / middle        — volatility proxy
      bb_pct_b      — (close - lower) / (upper - lower) — position within bands
      atr_pct       — atr_14 / close * 100             — normalised volatility
      vol_ratio_20  — volume / avg_volume_20            — relative volume spike
      rsi_slope     — RSI[t] - RSI[t-1]                — momentum of momentum
      macd_hist_slope — hist[t] - hist[t-1]            — MACD acceleration
    """
    df = await fetch_ohlcv(session, ticker, limit=300)
    if len(df) < 26:  # Minimum for MACD(12,26,9)
        logger.warning("Insufficient data for indicators", ticker=ticker, rows=len(df))
        return None

    close = df["close"]
    high = df["high"]
    low = df["low"]
    volume = df["volume"]

    rsi = calc_rsi(close)
    macd_line, sig_line, histogram = calc_macd(close)
    bb_upper, bb_middle, bb_lower = calc_bollinger_bands(close)
    sma_50 = calc_sma(close, 50)
    sma_200 = calc_sma(close, 200)
    atr = calc_atr(high, low, close)
    obv = calc_obv(close, volume)

    latest = df.index[-1]

    def safe(series: pd.Series) -> float | None:
        v = series.iloc[-1]
        return round(float(v), 4) if pd.notna(v) else None

    # ── Latest scalar values ───────────────────────────────────────────────────
    close_val  = float(close.iloc[-1])
    upper_val  = safe(bb_upper)
    middle_val = safe(bb_middle)
    lower_val  = safe(bb_lower)
    atr_val    = safe(atr)
    rsi_val    = safe(rsi)
    hist_val   = safe(histogram)

    # ── Extended ML features (computed in-process, no extra DB round-trip) ─────
    # Bollinger Bandwidth: normalised band width — proxy for volatility regime
    if upper_val is not None and lower_val is not None and middle_val and middle_val != 0:
        bb_bandwidth_val = round((upper_val - lower_val) / middle_val, 6)
    else:
        bb_bandwidth_val = None

    # Bollinger %B: price position within the bands — mean-reversion signal
    band_range = (upper_val - lower_val) if (upper_val is not None and lower_val is not None) else None
    if band_range and band_range != 0 and lower_val is not None:
        bb_pct_b_val = round((close_val - lower_val) / band_range, 6)
    else:
        bb_pct_b_val = None

    # ATR%: normalised volatility for cross-sectional comparisons
    if atr_val is not None and close_val != 0:
        atr_pct_val = round(atr_val / close_val * 100, 6)
    else:
        atr_pct_val = None

    # Relative Volume: latest volume vs 20-bar rolling average
    vol_series = df["volume"].replace(0, np.nan)
    avg_vol_20 = float(vol_series.iloc[-20:].mean()) if len(vol_series) >= 20 else None
    latest_vol = float(vol_series.iloc[-1]) if pd.notna(vol_series.iloc[-1]) else None
    if avg_vol_20 and avg_vol_20 != 0 and latest_vol is not None:
        vol_ratio_20_val = round(latest_vol / avg_vol_20, 4)
    else:
        vol_ratio_20_val = None

    # RSI Slope: momentum of momentum (first derivative of RSI)
    if len(rsi) >= 2 and pd.notna(rsi.iloc[-1]) and pd.notna(rsi.iloc[-2]):
        rsi_slope_val = round(float(rsi.iloc[-1]) - float(rsi.iloc[-2]), 4)
    else:
        rsi_slope_val = None

    # MACD Histogram Slope: acceleration / deceleration of MACD momentum
    if len(histogram) >= 2 and pd.notna(histogram.iloc[-1]) and pd.notna(histogram.iloc[-2]):
        macd_hist_slope_val = round(float(histogram.iloc[-1]) - float(histogram.iloc[-2]), 6)
    else:
        macd_hist_slope_val = None

    # ── Build indicator dict ───────────────────────────────────────────────────
    indicators = {
        "ticker":           ticker,
        "timestamp":        latest.to_pydatetime(),
        # Core indicators
        "rsi_14":           rsi_val,
        "macd":             safe(macd_line),
        "macd_signal":      safe(sig_line),
        "macd_hist":        hist_val,
        "sma_50":           safe(sma_50),
        "sma_200":          safe(sma_200),
        "bb_upper":         upper_val,
        "bb_middle":        middle_val,
        "bb_lower":         lower_val,
        "atr_14":           atr_val,
        "obv":              int(obv.iloc[-1]) if pd.notna(obv.iloc[-1]) else None,
        # Extended ML features
        "bb_bandwidth":     bb_bandwidth_val,
        "bb_pct_b":         bb_pct_b_val,
        "atr_pct":          atr_pct_val,
        "vol_ratio_20":     vol_ratio_20_val,
        "rsi_slope":        rsi_slope_val,
        "macd_hist_slope":  macd_hist_slope_val,
        # Transient — for signal computation, not persisted
        "close":            close_val,
    }

    await session.execute(
        text(
            """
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
                rsi_14           = EXCLUDED.rsi_14,
                macd             = EXCLUDED.macd,
                macd_signal      = EXCLUDED.macd_signal,
                macd_hist        = EXCLUDED.macd_hist,
                sma_50           = EXCLUDED.sma_50,
                sma_200          = EXCLUDED.sma_200,
                bb_upper         = EXCLUDED.bb_upper,
                bb_middle        = EXCLUDED.bb_middle,
                bb_lower         = EXCLUDED.bb_lower,
                atr_14           = EXCLUDED.atr_14,
                obv              = EXCLUDED.obv,
                bb_bandwidth     = EXCLUDED.bb_bandwidth,
                bb_pct_b         = EXCLUDED.bb_pct_b,
                atr_pct          = EXCLUDED.atr_pct,
                vol_ratio_20     = EXCLUDED.vol_ratio_20,
                rsi_slope        = EXCLUDED.rsi_slope,
                macd_hist_slope  = EXCLUDED.macd_hist_slope
            """
        ),
        indicators,
    )

    return indicators


async def get_latest_indicators(session: AsyncSession, ticker: str) -> dict | None:
    """Fetch the most recent indicator row for a ticker (includes ML feature columns)."""
    result = await session.execute(
        text(
            """
            SELECT ticker, timestamp, rsi_14, macd, macd_signal, macd_hist,
                   sma_50, sma_200, bb_upper, bb_middle, bb_lower, atr_14, obv,
                   bb_bandwidth, bb_pct_b, atr_pct, vol_ratio_20,
                   rsi_slope, macd_hist_slope,
                   fd_close, fd_obv, fd_macd_hist
            FROM technical_indicators
            WHERE ticker = :ticker
            ORDER BY timestamp DESC
            LIMIT 1
            """
        ),
        {"ticker": ticker},
    )
    row = result.fetchone()
    if row is None:
        return None
    return dict(row._mapping)
