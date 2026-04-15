"""Disclosures router: /api/v1/disclosures/*"""
from typing import Annotated
from fastapi import APIRouter, Query
from sqlalchemy import text
from api.disclosures.schemas import DisclosureSummary, DisclosureDetail, SentimentTimelineItem
from api.deps import DbDep

router = APIRouter()


@router.get("", response_model=list[DisclosureSummary])
async def list_disclosures(
    db: DbDep,
    ticker: Annotated[str | None, Query()] = None,
    sentiment: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Paginated disclosure feed. Filter by ticker or sentiment label."""
    base_query = """
        SELECT DISTINCT ON (d.id)
            d.id, d.source, d.title, d.url, d.published_at,
            d.sentiment_score, d.sentiment_label,
            ARRAY_AGG(ds.ticker) OVER (PARTITION BY d.id) AS tickers
        FROM disclosures d
        LEFT JOIN disclosure_stocks ds ON ds.disclosure_id = d.id
        WHERE 1=1
    """
    params: dict = {"limit": limit, "offset": offset}

    if ticker:
        base_query += " AND ds.ticker = :ticker"
        params["ticker"] = ticker
    if sentiment:
        base_query += " AND d.sentiment_label = :sentiment"
        params["sentiment"] = sentiment.upper()

    base_query += " ORDER BY d.id DESC, d.published_at DESC LIMIT :limit OFFSET :offset"

    result = await db.execute(text(base_query), params)
    rows = result.fetchall()

    return [
        DisclosureSummary(
            id=r[0],
            source=r[1],
            title=r[2],
            url=r[3],
            published_at=r[4].isoformat() if r[4] else "",
            sentiment_score=float(r[5]) if r[5] is not None else None,
            sentiment_label=r[6],
            tickers=[t for t in (r[7] or []) if t],
        )
        for r in rows
    ]


@router.get("/{disclosure_id}", response_model=DisclosureDetail)
async def get_disclosure(disclosure_id: int, db: DbDep):
    """Full disclosure detail including body and matched tickers."""
    result = await db.execute(
        text(
            """
            SELECT d.id, d.source, d.title, d.body, d.url, d.published_at,
                   d.sentiment_score, d.sentiment_label
            FROM disclosures d WHERE d.id = :id
            """
        ),
        {"id": disclosure_id},
    )
    d = result.fetchone()
    if d is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Disclosure not found")

    stocks_result = await db.execute(
        text(
            "SELECT ds.ticker, ds.confidence, s.name FROM disclosure_stocks ds "
            "JOIN stocks s ON s.ticker = ds.ticker WHERE ds.disclosure_id = :id"
        ),
        {"id": disclosure_id},
    )
    stock_rows = stocks_result.fetchall()

    return DisclosureDetail(
        id=d[0], source=d[1], title=d[2], body=d[3], url=d[4],
        published_at=d[5].isoformat() if d[5] else "",
        sentiment_score=float(d[6]) if d[6] is not None else None,
        sentiment_label=d[7],
        tickers=[r[0] for r in stock_rows],
        matched_stocks=[{"ticker": r[0], "confidence": float(r[1] or 0), "name": r[2]} for r in stock_rows],
    )


@router.get("/sentiment/{ticker}", response_model=list[SentimentTimelineItem])
async def sentiment_timeline(
    ticker: str,
    db: DbDep,
    limit: Annotated[int, Query(le=100)] = 30,
):
    """Sentiment timeline for a ticker — most recent disclosures mentioning it."""
    result = await db.execute(
        text(
            """
            SELECT d.published_at, d.sentiment_score, d.sentiment_label, d.title, d.source
            FROM disclosures d
            JOIN disclosure_stocks ds ON ds.disclosure_id = d.id
            WHERE ds.ticker = :ticker AND d.sentiment_score IS NOT NULL
            ORDER BY d.published_at DESC
            LIMIT :limit
            """
        ),
        {"ticker": ticker, "limit": limit},
    )
    rows = result.fetchall()
    return [
        SentimentTimelineItem(
            published_at=r[0].isoformat() if r[0] else "",
            sentiment_score=float(r[1]),
            sentiment_label=r[2] or "NEUTRAL",
            title=r[3],
            source=r[4],
        )
        for r in rows
    ]
