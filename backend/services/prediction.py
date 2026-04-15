"""
Rational Alpha — Prediction Aggregator (Rational Score)

Combines technical, fundamental, and sentiment signals into a single
"Rational Score" for each BIST ticker.

Formula:
    Rational Score = w1·Technical + w2·Fundamental + w3·Sentiment

Weights: technical=0.35, fundamental=0.35, sentiment=0.30

Output label mapping:
  +0.60 → +1.00  Strong Buy  (🟢)
  +0.20 → +0.60  Buy         (🟢)
  -0.20 → +0.20  Hold        (⚪)
  -0.60 → -0.20  Sell        (🔴)
  -1.00 → -0.60  Strong Sell (🔴)
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.technical_analysis import compute_technical_signal, get_latest_indicators
from services.fundamental_analysis import (
    compute_fundamental_signal,
    get_fundamentals,
)

logger = structlog.get_logger(__name__)

# ── Weights ────────────────────────────────────────────────────────────────────
W_TECHNICAL = 0.35
W_FUNDAMENTAL = 0.35
W_SENTIMENT = 0.30

# Exponential decay half-life for sentiment (hours)
SENTIMENT_HALF_LIFE_HOURS = 12.0


def _score_to_label(score: float) -> str:
    if score >= 0.60:
        return "Strong Buy"
    if score >= 0.20:
        return "Buy"
    if score >= -0.20:
        return "Hold"
    if score >= -0.60:
        return "Sell"
    return "Strong Sell"


def _score_to_color(score: float) -> str:
    if score >= 0.60:
        return "deep_green"
    if score >= 0.20:
        return "light_green"
    if score >= -0.20:
        return "gray"
    if score >= -0.60:
        return "light_red"
    return "deep_red"


# ── Sentiment Aggregation ──────────────────────────────────────────────────────

async def _get_weighted_sentiment(session: AsyncSession, ticker: str) -> float:
    """
    Fetch recent sentiment scores for a ticker and compute an
    exponentially time-decayed weighted average.

    Most recent disclosures get the highest weight.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)

    result = await session.execute(
        text(
            """
            SELECT d.sentiment_score, d.published_at
            FROM disclosures d
            JOIN disclosure_stocks ds ON ds.disclosure_id = d.id
            WHERE ds.ticker = :ticker
              AND d.published_at >= :cutoff
              AND d.sentiment_score IS NOT NULL
            ORDER BY d.published_at DESC
            LIMIT 20
            """
        ),
        {"ticker": ticker, "cutoff": cutoff.isoformat()},
    )
    rows = result.fetchall()

    if not rows:
        return 0.0

    now = datetime.now(timezone.utc)
    weighted_sum = 0.0
    weight_total = 0.0

    for row in rows:
        score = float(row[0])
        published_at = row[1]
        if published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=timezone.utc)

        age_hours = (now - published_at).total_seconds() / 3600.0
        weight = math.exp(-math.log(2) * age_hours / SENTIMENT_HALF_LIFE_HOURS)

        weighted_sum += weight * score
        weight_total += weight

    return round(weighted_sum / weight_total, 4) if weight_total > 0 else 0.0


_xgb_model = None

def get_xgb_model():
    global _xgb_model
    if _xgb_model is None:
        try:
            import joblib
            _xgb_model = joblib.load("/app/ml_models/rational_score_v1.joblib")
        except Exception as e:
            logger.warning("XGBoost model not found, falling back", error=str(e))
            _xgb_model = "fallback"
    return _xgb_model


async def compute_rational_score(
    session: AsyncSession,
    ticker: str,
    sector: str | None = None,
) -> dict[str, Any]:
    """
    Compute the full Rational Score for a given ticker.

    Returns:
    {
        "ticker": str,
        "rational_score": float,           # [-1, +1]
        ...
    """
    # 1. Technical signal (now AI-driven via XGBoost sub-ms Inference)
    model = get_xgb_model()
    technical_signal = 0.0
    
    if model and model != "fallback":
        import pandas as pd
        result = await session.execute(text("SELECT * FROM get_inference_feature_vector(:ticker)"), {"ticker": ticker})
        row = result.fetchone()
        
        if row:
            # Must strictly match the XGBoost trainer exactly
            feature_cols = [
                "gk_volatility_1h", "avg_intra_vol_5m",
                "rsi_14", "rsi_slope", "macd_hist", "macd_hist_slope", 
                "bb_bandwidth", "bb_pct_b", "atr_pct", "vol_ratio_20",
                "fd_close", "fd_obv", "fd_macd_hist"
            ]
            
            # Map Row to DataFrame with 1 record
            # Handle possible nulls from newly joined elements
            df_inf = pd.DataFrame([{c: getattr(row, c) or 0.0 for c in feature_cols}])
            
            try:
                probs = model.predict_proba(df_inf)[0]
                # probs matches [0:SELL, 1:HOLD, 2:BUY]
                prob_sell = probs[0]
                prob_buy = probs[2]
                technical_signal = prob_buy - prob_sell
            except Exception as e:
                logger.error("XGBoost prediction failed", error=str(e))
    else:
        # Fallback to old basic indicator mapping if ML pipeline is offline
        tech_indicators = await get_latest_indicators(session, ticker)
        if tech_indicators:
            from services.market_data import get_latest_price  # noqa: PLC0415
            price_data = await get_latest_price(session, ticker)
            if price_data:
                tech_indicators["close"] = price_data.get("price", float("nan"))
            technical_signal = compute_technical_signal(tech_indicators)

    # 2. Fundamental signal
    fundamentals = await get_fundamentals(ticker)
    fundamental_signal = compute_fundamental_signal(fundamentals, sector)

    # 3. Sentiment signal (time-decayed)
    sentiment_signal = await _get_weighted_sentiment(session, ticker)

    # 4. Weighted ensemble
    rational_score = (
        W_TECHNICAL * technical_signal
        + W_FUNDAMENTAL * fundamental_signal
        + W_SENTIMENT * sentiment_signal
    )
    rational_score = round(max(-1.0, min(1.0, rational_score)), 4)

    return {
        "ticker": ticker,
        "rational_score": rational_score,
        "label": _score_to_label(rational_score),
        "color": _score_to_color(rational_score),
        "components": {
            "technical": technical_signal,
            "fundamental": fundamental_signal,
            "sentiment": sentiment_signal,
        },
        "weights": {
            "technical": W_TECHNICAL,
            "fundamental": W_FUNDAMENTAL,
            "sentiment": W_SENTIMENT,
        },
        "fundamentals": fundamentals,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def compute_watchlist_scores(
    session: AsyncSession,
    tickers: list[str],
) -> list[dict[str, Any]]:
    """Compute Rational Scores for a list of tickers."""
    results = []
    for ticker in tickers:
        try:
            score = await compute_rational_score(session, ticker)
            results.append(score)
        except Exception as exc:
            logger.warning("Rational Score failed", ticker=ticker, error=str(exc))
    return results
