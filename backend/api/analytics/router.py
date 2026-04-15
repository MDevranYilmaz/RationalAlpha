"""Analytics router: /api/v1/analytics/*  and  /api/v1/stocks/{ticker}/analysis"""
from typing import Annotated
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text
from api.analytics.schemas import RationalScoreResponse, DCFRequest, DCFResponse
from api.deps import DbDep, CurrentUser
from services.prediction import compute_rational_score, compute_watchlist_scores
from services.fundamental_analysis import dcf_valuation, get_fundamentals
from services.market_data import get_latest_price

router = APIRouter()


@router.get("/stocks/{ticker}/analysis", response_model=RationalScoreResponse)
async def stock_analysis(ticker: str, db: DbDep):
    """Full Rational Score breakdown for a ticker."""
    stock_row = await db.execute(
        text("SELECT ticker, sector FROM stocks WHERE ticker = :t AND is_active = TRUE"),
        {"t": ticker},
    )
    stock = stock_row.fetchone()
    if stock is None:
        raise HTTPException(status_code=404, detail=f"Ticker {ticker} not found")

    result = await compute_rational_score(db, ticker, sector=stock[1])
    return RationalScoreResponse(**result)


@router.post("/stocks/{ticker}/dcf", response_model=DCFResponse)
async def dcf_calculator(ticker: str, body: DCFRequest, db: DbDep):
    """Run a DCF valuation for a ticker with user-supplied projections."""
    try:
        dcf = dcf_valuation(
            free_cash_flows=body.free_cash_flows,
            wacc=body.wacc,
            terminal_growth_rate=body.terminal_growth_rate,
            shares_outstanding=body.shares_outstanding,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    price_data = await get_latest_price(db, ticker)
    current_price = price_data["price"] if price_data else None

    margin_of_safety = None
    if current_price and current_price > 0:
        margin_of_safety = (
            (dcf["intrinsic_value_per_share"] - current_price) / current_price * 100
        )

    return DCFResponse(
        ticker=ticker,
        intrinsic_value_per_share=dcf["intrinsic_value_per_share"],
        pv_fcfs=dcf["pv_fcfs"],
        terminal_value=dcf["terminal_value"],
        pv_terminal=dcf["pv_terminal"],
        enterprise_value=dcf["enterprise_value"],
        current_price=current_price,
        margin_of_safety_pct=round(margin_of_safety, 2) if margin_of_safety else None,
    )


@router.get("/analytics/watchlist", response_model=list[RationalScoreResponse])
async def watchlist_scores(
    db: DbDep,
    user: CurrentUser,
    tickers: Annotated[str, Query(description="Comma-separated tickers")] = "",
):
    """Rational Scores for a comma-separated watchlist of tickers."""
    ticker_list = [t.strip().upper() for t in tickers.split(",") if t.strip()]
    if not ticker_list:
        # Default: BIST-30
        result = await db.execute(
            text("SELECT ticker FROM stocks WHERE is_bist30 = TRUE AND is_active = TRUE ORDER BY ticker")
        )
        ticker_list = [r[0] for r in result.fetchall()]

    scores = await compute_watchlist_scores(db, ticker_list)
    return [RationalScoreResponse(**s) for s in scores]
