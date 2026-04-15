"""Analytics API schemas."""
from pydantic import BaseModel


class RationalScoreResponse(BaseModel):
    ticker: str
    rational_score: float
    label: str
    color: str
    components: dict
    weights: dict
    fundamentals: dict
    timestamp: str


class DCFRequest(BaseModel):
    free_cash_flows: list[float]
    wacc: float
    terminal_growth_rate: float
    shares_outstanding: int


class DCFResponse(BaseModel):
    ticker: str
    intrinsic_value_per_share: float
    pv_fcfs: float
    terminal_value: float
    pv_terminal: float
    enterprise_value: float
    current_price: float | None
    margin_of_safety_pct: float | None
