"""Trading router: /api/v1/orders and /api/v1/portfolio"""
from typing import Annotated
from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import text
from api.trading.schemas import (
    OrderRequest, OrderResponse, PortfolioResponse, PositionResponse, CashLedgerItem
)
from api.deps import DbDep, CurrentUser
from services.paper_trading import submit_order, get_portfolio_summary, get_cash_balance

router = APIRouter()


# ── Orders ─────────────────────────────────────────────────────────────────────

@router.post("/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
async def create_order(body: OrderRequest, db: DbDep, user: CurrentUser):
    """Submit a BUY or SELL order."""
    result = await submit_order(
        db,
        user_id=user["id"],
        ticker=body.ticker,
        side=body.side,
        order_type=body.order_type,
        quantity=body.quantity,
        limit_price=body.limit_price,
    )
    if "error" in result:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["error"])
    return OrderResponse(**result)


@router.get("/orders", response_model=list[OrderResponse])
async def list_orders(
    db: DbDep,
    user: CurrentUser,
    ticker: Annotated[str | None, Query()] = None,
    order_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(le=200)] = 50,
):
    """User's order history."""
    query = (
        "SELECT id, user_id, ticker, side, order_type, quantity, limit_price, "
        "filled_price, filled_quantity, commission, bsmv, status, created_at, filled_at "
        "FROM orders WHERE user_id = :uid"
    )
    params: dict = {"uid": str(user["id"])}

    if ticker:
        query += " AND ticker = :ticker"
        params["ticker"] = ticker
    if order_status:
        query += " AND status = :status"
        params["status"] = order_status.upper()

    query += " ORDER BY created_at DESC LIMIT :limit"
    params["limit"] = limit

    result = await db.execute(text(query), params)
    rows = result.fetchall()

    orders = []
    for r in rows:
        orders.append(OrderResponse(
            id=str(r[0]), ticker=r[2], side=r[3], order_type=r[4],
            quantity=r[5], limit_price=float(r[6]) if r[6] else None,
            filled_price=float(r[7]) if r[7] else None,
            filled_quantity=r[8] or 0,
            commission=float(r[9]) if r[9] else 0.0,
            bsmv=float(r[10]) if r[10] else 0.0,
            status=r[11],
            created_at=r[12].isoformat() if r[12] else None,
            filled_at=r[13].isoformat() if r[13] else None,
        ))
    return orders


@router.delete("/orders/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_order(order_id: str, db: DbDep, user: CurrentUser):
    """Cancel a pending or open order."""
    result = await db.execute(
        text(
            "UPDATE orders SET status = 'CANCELLED' "
            "WHERE id = :id AND user_id = :uid AND status IN ('PENDING', 'OPEN') "
            "RETURNING id"
        ),
        {"id": order_id, "uid": str(user["id"])},
    )
    if result.fetchone() is None:
        raise HTTPException(status_code=404, detail="Order not found or cannot be cancelled")


# ── Portfolio ──────────────────────────────────────────────────────────────────

@router.get("/portfolio", response_model=PortfolioResponse)
async def get_portfolio(db: DbDep, user: CurrentUser):
    """Full portfolio snapshot with live P&L."""
    summary = await get_portfolio_summary(db, user["id"])
    positions = [PositionResponse(**p) for p in summary.pop("positions")]
    return PortfolioResponse(**summary, positions=positions)


@router.get("/portfolio/cash", response_model=list[CashLedgerItem])
async def cash_ledger(
    db: DbDep,
    user: CurrentUser,
    limit: Annotated[int, Query(le=200)] = 50,
):
    """Cash transaction history."""
    result = await db.execute(
        text(
            "SELECT id, amount, reason, reference_id, created_at "
            "FROM cash_ledger WHERE user_id = :uid ORDER BY created_at DESC LIMIT :limit"
        ),
        {"uid": str(user["id"]), "limit": limit},
    )
    rows = result.fetchall()
    return [
        CashLedgerItem(
            id=r[0],
            amount=float(r[1]),
            reason=r[2],
            reference_id=str(r[3]) if r[3] else None,
            created_at=r[4].isoformat() if r[4] else "",
        )
        for r in rows
    ]
