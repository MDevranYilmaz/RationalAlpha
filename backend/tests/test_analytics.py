"""
Analytics engine unit tests.
No database required — tests pure computation functions.
"""

import pytest
from services.technical_analysis import (
    calc_rsi, calc_macd, calc_bollinger_bands, calc_sma, calc_atr, calc_obv,
    compute_technical_signal,
)
import pandas as pd
import numpy as np


def make_close_series(n: int = 100, trend: str = "up") -> pd.Series:
    """Generate synthetic close price series."""
    np.random.seed(42)
    if trend == "up":
        prices = 100 + np.cumsum(np.random.normal(0.5, 1, n))
    elif trend == "down":
        prices = 200 - np.cumsum(np.random.normal(0.5, 1, n))
    else:
        prices = 100 + np.random.normal(0, 2, n)
    return pd.Series(prices, dtype=float)


class TestRSI:
    def test_rsi_range(self):
        close = make_close_series(100)
        rsi = calc_rsi(close)
        valid = rsi.dropna()
        assert (valid >= 0).all() and (valid <= 100).all()

    def test_rsi_uptrend_high(self):
        close = make_close_series(100, "up")
        rsi = calc_rsi(close)
        # Uptrend should push RSI above 50
        assert rsi.iloc[-1] > 50

    def test_rsi_downtrend_low(self):
        close = make_close_series(100, "down")
        rsi = calc_rsi(close)
        assert rsi.iloc[-1] < 50


class TestMACD:
    def test_macd_components(self):
        close = make_close_series(100)
        macd, signal, hist = calc_macd(close)
        assert len(macd) == len(close)
        assert len(signal) == len(close)
        # Histogram = MACD - Signal
        valid_idx = hist.dropna().index
        assert (abs(hist[valid_idx] - (macd[valid_idx] - signal[valid_idx])) < 1e-8).all()


class TestBollingerBands:
    def test_bb_ordering(self):
        close = make_close_series(100)
        upper, middle, lower = calc_bollinger_bands(close)
        valid = pd.concat([upper, middle, lower], axis=1).dropna()
        assert (valid.iloc[:, 0] >= valid.iloc[:, 1]).all()  # upper >= middle
        assert (valid.iloc[:, 1] >= valid.iloc[:, 2]).all()  # middle >= lower


class TestCompositeSignal:
    def test_signal_range(self):
        indicators = {
            "rsi_14": 55.0,
            "macd": 2.5, "macd_signal": 2.0, "macd_hist": 0.5,
            "sma_50": 110.0, "sma_200": 100.0,
            "close": 112.0, "bb_upper": 120.0, "bb_middle": 108.0, "bb_lower": 96.0,
        }
        signal = compute_technical_signal(indicators)
        assert -1.0 <= signal <= 1.0

    def test_all_bullish(self):
        indicators = {
            "rsi_14": 25.0,  # Oversold
            "macd": 1.0, "macd_signal": 0.5, "macd_hist": 0.5,  # Positive
            "sma_50": 120.0, "sma_200": 100.0,  # Golden cross
            "close": 95.0, "bb_upper": 120.0, "bb_middle": 108.0, "bb_lower": 96.0,  # Near lower
        }
        signal = compute_technical_signal(indicators)
        assert signal > 0  # Should be bullish overall

    def test_all_bearish(self):
        indicators = {
            "rsi_14": 78.0,  # Overbought
            "macd": -1.0, "macd_signal": -0.5, "macd_hist": -0.5,  # Negative
            "sma_50": 90.0, "sma_200": 110.0,  # Death cross
            "close": 125.0, "bb_upper": 120.0, "bb_middle": 108.0, "bb_lower": 96.0,  # Above upper
        }
        signal = compute_technical_signal(indicators)
        assert signal < 0  # Should be bearish overall
