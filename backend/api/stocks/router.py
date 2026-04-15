"""Stocks router: /api/v1/stocks/*"""
from typing import Annotated
from fastapi import APIRouter, Query, HTTPException
from api.stocks.schemas import StockSummary, StockDetail, PriceBar, IndicatorSnapshot
from api.deps import DbDep
from services.market_data import get_all_stocks_with_prices, get_latest_price, get_price_history
from services.technical_analysis import get_latest_indicators

router = APIRouter()


@router.get("", response_model=list[StockSummary])
async def list_stocks(db: DbDep, bist30_only: bool = True):
    """List all tracked stocks with latest prices."""
    stocks = await get_all_stocks_with_prices(db)
    if bist30_only:
        stocks = [s for s in stocks if s["is_bist30"]]
    return [
        StockSummary(
            ticker=s["ticker"],
            name=s["name"],
            sector=s["sector"],
            is_bist30=s["is_bist30"],
            price=s.get("price"),
            change=s.get("change"),
            change_pct=s.get("change_pct"),
            volume=s.get("volume"),
            rsi_14=s.get("rsi_14"),
            macd_hist=s.get("macd_hist"),
            sma_50=s.get("sma_50"),
            sma_200=s.get("sma_200"),
            rational_score=s.get("rational_score"),
        )
        for s in stocks
    ]


@router.get("/{ticker}", response_model=StockDetail)
async def get_stock(ticker: str, db: DbDep):
    """Stock detail with latest price and technical indicators."""
    from sqlalchemy import text
    stock_row = await db.execute(
        text("SELECT ticker, name, sector, is_bist30 FROM stocks WHERE ticker = :t"),
        {"t": ticker},
    )
    stock = stock_row.fetchone()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"Ticker {ticker} not found")

    price = await get_latest_price(db, ticker)
    indicators = await get_latest_indicators(db, ticker)

    ind_schema = None
    if indicators:
        ind_schema = IndicatorSnapshot(
            ticker=indicators.get("ticker", ticker),
            timestamp=str(indicators.get("timestamp", "")),
            rsi_14=indicators.get("rsi_14"),
            macd=indicators.get("macd"),
            macd_signal=indicators.get("macd_signal"),
            macd_hist=indicators.get("macd_hist"),
            sma_50=indicators.get("sma_50"),
            sma_200=indicators.get("sma_200"),
            bb_upper=indicators.get("bb_upper"),
            bb_middle=indicators.get("bb_middle"),
            bb_lower=indicators.get("bb_lower"),
            atr_14=indicators.get("atr_14"),
            obv=indicators.get("obv"),
        )

    return StockDetail(
        ticker=stock[0],
        name=stock[1],
        sector=stock[2],
        is_bist30=stock[3],
        price=price["price"] if price else None,
        change=price["change"] if price else None,
        change_pct=price["change_pct"] if price else None,
        volume=price["volume"] if price else None,
        indicators=ind_schema,
    )


@router.get("/{ticker}/history", response_model=list[PriceBar])
async def get_history(
    ticker: str,
    db: DbDep,
    period: Annotated[str, Query()] = "1y",
    interval: Annotated[str, Query()] = "1d",
):
    """Historical OHLCV data. period: 1w|1m|3m|6m|1y|5y"""
    bars = await get_price_history(db, ticker, period, interval)
    return [PriceBar(**b) for b in bars]


@router.get("/{ticker}/indicators", response_model=IndicatorSnapshot)
async def get_indicators(ticker: str, db: DbDep):
    """Latest technical indicators for a ticker."""
    indicators = await get_latest_indicators(db, ticker)
    if indicators is None:
        raise HTTPException(status_code=404, detail="Indicators not yet computed for this ticker")
    return IndicatorSnapshot(
        ticker=indicators.get("ticker", ticker),
        timestamp=str(indicators.get("timestamp", "")),
        rsi_14=indicators.get("rsi_14"),
        macd=indicators.get("macd"),
        macd_signal=indicators.get("macd_signal"),
        macd_hist=indicators.get("macd_hist"),
        sma_50=indicators.get("sma_50"),
        sma_200=indicators.get("sma_200"),
        bb_upper=indicators.get("bb_upper"),
        bb_middle=indicators.get("bb_middle"),
        bb_lower=indicators.get("bb_lower"),
        atr_14=indicators.get("atr_14"),
        obv=indicators.get("obv"),
    )
