"""Trading API schemas."""
from pydantic import BaseModel, Field


class OrderRequest(BaseModel):
    ticker: str
    side: str = Field(..., pattern="^(BUY|SELL)$")
    order_type: str = Field(..., pattern="^(MARKET|LIMIT)$")
    quantity: int = Field(..., gt=0)
    limit_price: float | None = Field(None, gt=0)


class OrderResponse(BaseModel):
    id: str
    ticker: str
    side: str
    order_type: str
    quantity: int
    limit_price: float | None
    filled_price: float | None
    filled_quantity: int
    commission: float | None
    bsmv: float | None
    status: str
    created_at: str | None
    filled_at: str | None


class PositionResponse(BaseModel):
    ticker: str
    name: str | None
    sector: str | None
    quantity: int
    avg_cost: float
    current_price: float | None
    market_value: float | None
    cost_basis: float | None
    unrealized_pnl: float | None
    unrealized_pnl_pct: float | None
    daily_pnl: float | None
    daily_change_pct: float | None
    realized_pnl: float


class PortfolioResponse(BaseModel):
    cash_balance: float
    total_market_value: float
    total_portfolio_value: float
    initial_capital: float
    total_pnl: float
    total_return_pct: float
    total_realized_pnl: float
    unrealized_pnl: float
    positions: list[PositionResponse]
    position_count: int


class CashLedgerItem(BaseModel):
    id: int
    amount: float
    reason: str
    reference_id: str | None
    created_at: str
