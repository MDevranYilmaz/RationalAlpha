"""Stocks API schemas."""
from datetime import datetime
from pydantic import BaseModel


class StockSummary(BaseModel):
    ticker: str
    name: str
    sector: str | None
    is_bist30: bool
    price: float | None
    change: float | None
    change_pct: float | None
    volume: int | None
    rsi_14: float | None = None
    macd_hist: float | None = None
    sma_50: float | None = None
    sma_200: float | None = None
    rational_score: float | None = None


class PriceBar(BaseModel):
    timestamp: str
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: int | None


class IndicatorSnapshot(BaseModel):
    ticker: str
    timestamp: str | None
    rsi_14: float | None
    macd: float | None
    macd_signal: float | None
    macd_hist: float | None
    sma_50: float | None
    sma_200: float | None
    bb_upper: float | None
    bb_middle: float | None
    bb_lower: float | None
    atr_14: float | None
    obv: int | None


class StockDetail(BaseModel):
    ticker: str
    name: str
    sector: str | None
    is_bist30: bool
    price: float | None
    change: float | None
    change_pct: float | None
    volume: int | None
    indicators: IndicatorSnapshot | None
