"""
Rational Alpha — Paper Trading Engine

Handles order validation, execution, position tracking, and cash ledger.

Business rules:
  - Commission: 0.188% of trade value
  - BSMV: 5% of commission (Banking and Insurance Transaction Tax)
  - Market orders: filled immediately at latest available price
  - Limit orders: queued, filled when market price crosses limit
  - Short selling: disabled (MVP)
  - Margin trading: disabled (MVP)
  - Minimum lot: 1 share
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from core.events import event_bus
from services.market_data import get_latest_price

logger = structlog.get_logger(__name__)


# ── Commission Calculation ─────────────────────────────────────────────────────

def calculate_costs(trade_value: float) -> tuple[float, float]:
    """
    Returns (commission, bsmv) for a trade of given value.
    commission = trade_value × 0.00188
    bsmv = commission × 0.05
    """
    commission = trade_value * settings.COMMISSION_RATE
    bsmv = commission * settings.BSMV_RATE
    return round(commission, 4), round(bsmv, 4)


# ── Cash Balance ───────────────────────────────────────────────────────────────

async def get_cash_balance(session: AsyncSession, user_id: uuid.UUID) -> float:
    """Sum all cash ledger entries to get current cash balance."""
    result = await session.execute(
        text("SELECT COALESCE(SUM(amount), 0) FROM cash_ledger WHERE user_id = :uid"),
        {"uid": str(user_id)},
    )
    return float(result.scalar() or 0.0)


async def _credit_cash(
    session: AsyncSession,
    user_id: uuid.UUID,
    amount: float,
    reason: str,
    reference_id: uuid.UUID | None = None,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO cash_ledger (user_id, amount, reason, reference_id)
            VALUES (:uid, :amount, :reason, :ref_id)
            """
        ),
        {"uid": str(user_id), "amount": amount, "reason": reason, "ref_id": str(reference_id) if reference_id else None},
    )


async def _debit_cash(
    session: AsyncSession,
    user_id: uuid.UUID,
    amount: float,
    reason: str,
    reference_id: uuid.UUID | None = None,
) -> None:
    await _credit_cash(session, user_id, -amount, reason, reference_id)


# ── Position Helpers ───────────────────────────────────────────────────────────

async def get_position(
    session: AsyncSession,
    user_id: uuid.UUID,
    ticker: str,
) -> dict[str, Any] | None:
    """Fetch a single position row."""
    result = await session.execute(
        text(
            "SELECT user_id, ticker, quantity, avg_cost, realized_pnl "
            "FROM positions WHERE user_id = :uid AND ticker = :ticker"
        ),
        {"uid": str(user_id), "ticker": ticker},
    )
    row = result.fetchone()
    if row is None:
        return None
    return {"user_id": str(row[0]), "ticker": row[1], "quantity": row[2],
            "avg_cost": float(row[3]), "realized_pnl": float(row[4])}


async def get_all_positions(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    """Fetch all open positions for a user."""
    result = await session.execute(
        text(
            """
            SELECT p.ticker, p.quantity, p.avg_cost, p.realized_pnl,
                   s.name, s.sector
            FROM positions p
            JOIN stocks s ON s.ticker = p.ticker
            WHERE p.user_id = :uid AND p.quantity > 0
            ORDER BY p.ticker
            """
        ),
        {"uid": str(user_id)},
    )
    rows = result.fetchall()
    return [
        {
            "ticker": r[0],
            "quantity": r[1],
            "avg_cost": float(r[2]),
            "realized_pnl": float(r[3]),
            "name": r[4],
            "sector": r[5],
        }
        for r in rows
    ]


# ── Order Submission ───────────────────────────────────────────────────────────

async def submit_order(
    session: AsyncSession,
    user_id: uuid.UUID,
    ticker: str,
    side: str,           # BUY | SELL
    order_type: str,     # MARKET | LIMIT
    quantity: int,
    limit_price: float | None = None,
) -> dict[str, Any]:
    """
    Submit a new paper-trading order.

    MARKET orders are filled immediately.
    LIMIT orders are stored as OPEN and filled when price is favourable.

    Returns the completed order dict.
    """
    # ── Validate inputs ────────────────────────────────────────────────────────
    if side not in ("BUY", "SELL"):
        return {"error": "side must be BUY or SELL"}
    if order_type not in ("MARKET", "LIMIT"):
        return {"error": "order_type must be MARKET or LIMIT"}
    if quantity <= 0:
        return {"error": "quantity must be positive"}
    if order_type == "LIMIT" and (limit_price is None or limit_price <= 0):
        return {"error": "LIMIT orders require a valid limit_price"}

    # ── Verify stock exists ────────────────────────────────────────────────────
    stock_check = await session.execute(
        text("SELECT ticker FROM stocks WHERE ticker = :t AND is_active = TRUE"),
        {"t": ticker},
    )
    if stock_check.fetchone() is None:
        return {"error": f"Ticker {ticker} not found or inactive"}

    # ── Create order record ────────────────────────────────────────────────────
    order_id = uuid.uuid4()
    await session.execute(
        text(
            """
            INSERT INTO orders (id, user_id, ticker, side, order_type, quantity,
                                limit_price, status)
            VALUES (:id, :uid, :ticker, :side, :otype, :qty, :lprice, 'VALIDATING')
            """
        ),
        {
            "id": str(order_id),
            "uid": str(user_id),
            "ticker": ticker,
            "side": side,
            "otype": order_type,
            "qty": quantity,
            "lprice": limit_price,
        },
    )

    # ── Get execution price ────────────────────────────────────────────────────
    if order_type == "MARKET":
        price_data = await get_latest_price(session, ticker)
        if price_data is None:
            await _update_order_status(session, order_id, "REJECTED",
                                       reason="No market price available")
            return {"error": "No market price available for this ticker"}
        exec_price = price_data["price"]
    else:
        # Limit orders go to OPEN state, not filled yet
        await _update_order_status(session, order_id, "OPEN")
        await session.commit()
        return await _get_order_dict(session, order_id)

    # ── Validate balance / position ────────────────────────────────────────────
    trade_value = exec_price * quantity
    commission, bsmv = calculate_costs(trade_value)
    total_cost = trade_value + commission + bsmv

    if side == "BUY":
        cash = await get_cash_balance(session, user_id)
        if cash < total_cost:
            await _update_order_status(session, order_id, "REJECTED",
                                       reason="Insufficient cash balance")
            return {"error": f"Insufficient balance. Need ₺{total_cost:.2f}, have ₺{cash:.2f}"}

    if side == "SELL":
        pos = await get_position(session, user_id, ticker)
        held = pos["quantity"] if pos else 0
        if held < quantity:
            await _update_order_status(session, order_id, "REJECTED",
                                       reason="Insufficient position")
            return {"error": f"Insufficient position. Have {held} shares, selling {quantity}"}

    # ── Execute ────────────────────────────────────────────────────────────────
    await _execute_order(
        session, user_id, order_id, ticker, side, quantity, exec_price, commission, bsmv
    )
    return await _get_order_dict(session, order_id)


async def _execute_order(
    session: AsyncSession,
    user_id: uuid.UUID,
    order_id: uuid.UUID,
    ticker: str,
    side: str,
    quantity: int,
    price: float,
    commission: float,
    bsmv: float,
) -> None:
    """Fill an order: update position, debit/credit cash, mark order FILLED."""
    trade_value = price * quantity
    now = datetime.now(timezone.utc)

    # ── Update order ───────────────────────────────────────────────────────────
    await session.execute(
        text(
            """
            UPDATE orders SET
                status = 'FILLED',
                filled_price = :price,
                filled_quantity = :qty,
                commission = :commission,
                bsmv = :bsmv,
                filled_at = :now
            WHERE id = :id
            """
        ),
        {
            "price": price,
            "qty": quantity,
            "commission": commission,
            "bsmv": bsmv,
            "now": now.isoformat(),
            "id": str(order_id),
        },
    )

    # ── Update position ────────────────────────────────────────────────────────
    if side == "BUY":
        # Upsert: VWAP average cost
        existing = await get_position(session, user_id, ticker)
        if existing and existing["quantity"] > 0:
            old_qty = existing["quantity"]
            old_cost = existing["avg_cost"]
            new_qty = old_qty + quantity
            new_avg = (old_qty * old_cost + quantity * price) / new_qty
            await session.execute(
                text(
                    "UPDATE positions SET quantity = :q, avg_cost = :ac "
                    "WHERE user_id = :uid AND ticker = :t"
                ),
                {"q": new_qty, "ac": new_avg, "uid": str(user_id), "t": ticker},
            )
        else:
            await session.execute(
                text(
                    """
                    INSERT INTO positions (user_id, ticker, quantity, avg_cost)
                    VALUES (:uid, :t, :q, :ac)
                    ON CONFLICT (user_id, ticker) DO UPDATE SET
                        quantity = EXCLUDED.quantity, avg_cost = EXCLUDED.avg_cost
                    """
                ),
                {"uid": str(user_id), "t": ticker, "q": quantity, "ac": price},
            )
        # Debit cash
        await _debit_cash(session, user_id, trade_value, "BUY", order_id)
        await _debit_cash(session, user_id, commission, "COMMISSION", order_id)
        await _debit_cash(session, user_id, bsmv, "BSMV", order_id)

    elif side == "SELL":
        existing = await get_position(session, user_id, ticker)
        avg_cost = existing["avg_cost"] if existing else 0.0
        new_qty = (existing["quantity"] - quantity) if existing else 0
        realized = (price - avg_cost) * quantity

        await session.execute(
            text(
                """
                UPDATE positions SET
                    quantity = :q,
                    realized_pnl = realized_pnl + :realized
                WHERE user_id = :uid AND ticker = :t
                """
            ),
            {"q": new_qty, "realized": realized, "uid": str(user_id), "t": ticker},
        )
        # Credit proceed, debit fees
        await _credit_cash(session, user_id, trade_value, "SELL", order_id)
        await _debit_cash(session, user_id, commission, "COMMISSION", order_id)
        await _debit_cash(session, user_id, bsmv, "BSMV", order_id)

    # ── Publish trade event ────────────────────────────────────────────────────
    try:
        await event_bus.publish(
            "trade.order_executed",
            {
                "user_id": str(user_id),
                "order_id": str(order_id),
                "ticker": ticker,
                "side": side,
                "quantity": quantity,
                "price": price,
                "commission": commission,
                "bsmv": bsmv,
                "timestamp": now.isoformat(),
            },
        )
    except Exception:
        pass  # Non-critical


async def _update_order_status(
    session: AsyncSession,
    order_id: uuid.UUID,
    status: str,
    reason: str | None = None,
) -> None:
    await session.execute(
        text("UPDATE orders SET status = :s WHERE id = :id"),
        {"s": status, "id": str(order_id)},
    )


async def _get_order_dict(session: AsyncSession, order_id: uuid.UUID) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT id, user_id, ticker, side, order_type, quantity,
                   limit_price, filled_price, filled_quantity,
                   commission, bsmv, status, created_at, filled_at
            FROM orders WHERE id = :id
            """
        ),
        {"id": str(order_id)},
    )
    row = result.fetchone()
    if row is None:
        return {}
    cols = ["id", "user_id", "ticker", "side", "order_type", "quantity",
            "limit_price", "filled_price", "filled_quantity",
            "commission", "bsmv", "status", "created_at", "filled_at"]
    d = dict(zip(cols, row))
    for k in ["id", "user_id"]:
        d[k] = str(d[k])
    for k in ["limit_price", "filled_price", "commission", "bsmv"]:
        d[k] = float(d[k]) if d[k] is not None else None
    for k in ["created_at", "filled_at"]:
        d[k] = d[k].isoformat() if d[k] else None
    return d


# ── Portfolio Summary ──────────────────────────────────────────────────────────

async def get_portfolio_summary(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> dict[str, Any]:
    """
    Full portfolio snapshot with live P&L for all positions.
    """
    positions = await get_all_positions(session, user_id)
    cash = await get_cash_balance(session, user_id)

    total_market_value = 0.0
    total_cost = 0.0
    total_realized_pnl = 0.0
    enriched_positions = []

    for pos in positions:
        price_data = await get_latest_price(session, pos["ticker"])
        current_price = price_data["price"] if price_data else pos["avg_cost"]

        market_value = pos["quantity"] * current_price
        cost_basis = pos["quantity"] * pos["avg_cost"]
        unrealized_pnl = market_value - cost_basis
        unrealized_pnl_pct = (unrealized_pnl / cost_basis * 100) if cost_basis else 0.0
        daily_change = price_data["change"] if price_data else 0.0
        daily_pnl = pos["quantity"] * daily_change

        total_market_value += market_value
        total_cost += cost_basis
        total_realized_pnl += pos["realized_pnl"]

        enriched_positions.append(
            {
                **pos,
                "current_price": current_price,
                "market_value": round(market_value, 2),
                "cost_basis": round(cost_basis, 2),
                "unrealized_pnl": round(unrealized_pnl, 2),
                "unrealized_pnl_pct": round(unrealized_pnl_pct, 4),
                "daily_pnl": round(daily_pnl, 2),
                "daily_change_pct": price_data["change_pct"] if price_data else 0.0,
            }
        )

    total_portfolio_value = cash + total_market_value
    # Get initial capital from user record
    user_result = await session.execute(
        text("SELECT initial_capital FROM users WHERE id = :uid"),
        {"uid": str(user_id)},
    )
    user_row = user_result.fetchone()
    initial_capital = float(user_row[0]) if user_row else settings.DEFAULT_VIRTUAL_CAPITAL

    total_pnl = total_portfolio_value - initial_capital
    total_return_pct = (total_pnl / initial_capital * 100) if initial_capital else 0.0

    return {
        "cash_balance": round(cash, 2),
        "total_market_value": round(total_market_value, 2),
        "total_portfolio_value": round(total_portfolio_value, 2),
        "initial_capital": round(initial_capital, 2),
        "total_pnl": round(total_pnl, 2),
        "total_return_pct": round(total_return_pct, 4),
        "total_realized_pnl": round(total_realized_pnl, 2),
        "unrealized_pnl": round(total_market_value - total_cost, 2),
        "positions": enriched_positions,
        "position_count": len(enriched_positions),
    }


# ── Initial Capital Setup ──────────────────────────────────────────────────────

async def setup_initial_capital(session: AsyncSession, user_id: uuid.UUID, amount: float) -> None:
    """Credit the initial virtual capital for a new user."""
    await _credit_cash(session, user_id, amount, "INITIAL")
