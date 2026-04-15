"""
Rational Alpha — Fundamental Analysis Service

Fetches fundamental metrics from yfinance and computes:
  - P/E Ratio, P/B Ratio, Dividend Yield
  - Beta (vs XU100 index from 1-year daily returns)
  - Simplified DCF valuation

Returns a normalized fundamental signal in [-1, +1] for the Rational Score.
"""

from __future__ import annotations

import asyncio
from typing import Any

import numpy as np
import pandas as pd
import structlog
import yfinance as yf

logger = structlog.get_logger(__name__)


# ── Metric Fetching ────────────────────────────────────────────────────────────

def _fetch_info(ticker: str) -> dict[str, Any]:
    """Fetch yfinance ticker info dict. Returns empty dict on failure."""
    try:
        info = yf.Ticker(ticker).info
        return info if isinstance(info, dict) else {}
    except Exception as exc:
        logger.warning("yfinance info fetch failed", ticker=ticker, error=str(exc))
        return {}


def _safe_float(info: dict, key: str) -> float | None:
    """Safely extract a float from yfinance info dict."""
    val = info.get(key)
    if val is None:
        return None
    try:
        f = float(val)
        return f if not np.isnan(f) else None
    except (TypeError, ValueError):
        return None


async def get_fundamentals(ticker: str) -> dict[str, Any]:
    """
    Fetch fundamental metrics for a BIST ticker.
    All yfinance calls are run in a thread pool to avoid blocking the event loop.
    """
    info = await asyncio.to_thread(_fetch_info, ticker)

    return {
        "ticker": ticker,
        "pe_ratio": _safe_float(info, "trailingPE"),
        "forward_pe": _safe_float(info, "forwardPE"),
        "pb_ratio": _safe_float(info, "priceToBook"),
        "dividend_yield": _safe_float(info, "dividendYield"),
        "market_cap": _safe_float(info, "marketCap"),
        "enterprise_value": _safe_float(info, "enterpriseValue"),
        "revenue": _safe_float(info, "totalRevenue"),
        "net_income": _safe_float(info, "netIncomeToCommon"),
        "free_cash_flow": _safe_float(info, "freeCashflow"),
        "shares_outstanding": _safe_float(info, "sharesOutstanding"),
        "current_price": _safe_float(info, "currentPrice") or _safe_float(info, "regularMarketPrice"),
        "52w_high": _safe_float(info, "fiftyTwoWeekHigh"),
        "52w_low": _safe_float(info, "fiftyTwoWeekLow"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
    }


# ── Beta Calculation ───────────────────────────────────────────────────────────

def _compute_beta(stock_returns: pd.Series, market_returns: pd.Series) -> float | None:
    """
    Beta = Cov(Ri, Rm) / Var(Rm)
    Both series must be aligned by date.
    """
    aligned = pd.concat([stock_returns, market_returns], axis=1).dropna()
    if len(aligned) < 30:
        return None
    cov_matrix = aligned.cov()
    variance_market = aligned.iloc[:, 1].var()
    if variance_market == 0:
        return None
    return round(cov_matrix.iloc[0, 1] / variance_market, 4)


async def get_beta(ticker: str, market_ticker: str = "XU100.IS") -> float | None:
    """
    Compute 1-year beta vs BIST-100 index.
    """
    def _fetch_returns():
        data = yf.download(
            [ticker, market_ticker],
            period="1y",
            interval="1d",
            auto_adjust=True,
            progress=False,
        )
        if data.empty:
            return None, None

        if isinstance(data.columns, pd.MultiIndex):
            close = data["Close"] if "Close" in data.columns.get_level_values(0) else data["close"]
        else:
            close = data

        stock_close = close.get(ticker, close.get(ticker.upper()))
        market_close = close.get(market_ticker, close.get(market_ticker.upper()))

        if stock_close is None or market_close is None:
            return None, None

        return stock_close.pct_change().dropna(), market_close.pct_change().dropna()

    try:
        stock_ret, market_ret = await asyncio.to_thread(_fetch_returns)
        if stock_ret is None:
            return None
        return _compute_beta(stock_ret, market_ret)
    except Exception as exc:
        logger.warning("Beta computation failed", ticker=ticker, error=str(exc))
        return None


# ── DCF Calculator ─────────────────────────────────────────────────────────────

def dcf_valuation(
    free_cash_flows: list[float],
    wacc: float,
    terminal_growth_rate: float,
    shares_outstanding: int,
) -> dict[str, float]:
    """
    Simplified DCF: present value of projected FCFs + Gordon Growth terminal value.

    Returns:
        {
            "intrinsic_value_per_share": float,
            "pv_fcfs": float,
            "terminal_value": float,
            "pv_terminal": float,
            "enterprise_value": float,
        }
    """
    if wacc <= terminal_growth_rate:
        raise ValueError("WACC must be greater than terminal growth rate")
    if not free_cash_flows:
        raise ValueError("free_cash_flows must be non-empty")

    n = len(free_cash_flows)

    pv_fcfs = sum(
        fcf / (1 + wacc) ** (t + 1)
        for t, fcf in enumerate(free_cash_flows)
    )

    terminal_value = (
        free_cash_flows[-1] * (1 + terminal_growth_rate) / (wacc - terminal_growth_rate)
    )
    pv_terminal = terminal_value / (1 + wacc) ** n

    enterprise_value = pv_fcfs + pv_terminal
    intrinsic_value = enterprise_value / max(shares_outstanding, 1)

    return {
        "intrinsic_value_per_share": round(intrinsic_value, 4),
        "pv_fcfs": round(pv_fcfs, 2),
        "terminal_value": round(terminal_value, 2),
        "pv_terminal": round(pv_terminal, 2),
        "enterprise_value": round(enterprise_value, 2),
    }


# ── Fundamental Signal ─────────────────────────────────────────────────────────

# Sector-average P/E for BIST sectors (approximate 2025 values)
SECTOR_PE_AVERAGES: dict[str, float] = {
    "Banking": 6.0,
    "Retail": 14.0,
    "Automotive": 10.0,
    "Aviation": 8.0,
    "Energy": 9.0,
    "Chemicals": 12.0,
    "Steel": 8.0,
    "Conglomerate": 10.0,
    "Telecom": 11.0,
    "Mining": 15.0,
    "Real Estate": 12.0,
    "Consumer Durables": 13.0,
    "Defense": 18.0,
    "Glass": 10.0,
    "Construction": 9.0,
}
DEFAULT_SECTOR_PE = 11.0


def compute_fundamental_signal(
    fundamentals: dict[str, Any],
    sector: str | None = None,
) -> float:
    """
    Aggregate fundamental metrics into a signal in [-1, +1].
    Lower P/E vs sector avg → bullish; higher → bearish.
    """
    signals = []

    pe = fundamentals.get("pe_ratio")
    if pe is not None and pe > 0:
        sector_pe = SECTOR_PE_AVERAGES.get(sector or "", DEFAULT_SECTOR_PE)
        pe_deviation = (sector_pe - pe) / sector_pe  # positive = undervalued
        signals.append(max(-1.0, min(1.0, pe_deviation)))

    pb = fundamentals.get("pb_ratio")
    if pb is not None:
        # P/B < 1 = potentially undervalued
        pb_signal = max(-1.0, min(1.0, (1.5 - pb) / 1.5))
        signals.append(pb_signal)

    div_yield = fundamentals.get("dividend_yield")
    if div_yield is not None and div_yield > 0:
        # Yield > 5% = bullish signal for value investors
        yield_signal = min(1.0, div_yield / 0.05)
        signals.append(yield_signal * 0.5)  # Lower weight

    if not signals:
        return 0.0

    return round(sum(signals) / len(signals), 4)
