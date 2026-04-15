"""
Rational Alpha — Position & CashLedger ORM Models

Position: per-user, per-ticker holding with VWAP cost basis.
CashLedger: double-entry style cash flow log for audit trail.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, Numeric, String, func

if TYPE_CHECKING:
    from .user import User
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base


class Position(Base):
    """
    Current stock holding for a user.
    `avg_cost` is the volume-weighted average purchase price (VWAP).
    Updated atomically on every filled order.
    """

    __tablename__ = "positions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    ticker: Mapped[str] = mapped_column(
        String(20),
        ForeignKey("stocks.ticker", ondelete="RESTRICT"),
        primary_key=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_cost: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    realized_pnl: Mapped[float] = mapped_column(Numeric(15, 4), nullable=False, default=0)

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="positions")

    def __repr__(self) -> str:
        return f"<Position {self.user_id}/{self.ticker} qty={self.quantity}>"


class CashLedger(Base):
    """
    Immutable cash flow record. Each debit/credit is a new row.
    Reasons: INITIAL | BUY | SELL | COMMISSION | BSMV
    Running balance = sum of all entries for a user.
    """

    __tablename__ = "cash_ledger"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    amount: Mapped[float] = mapped_column(
        Numeric(15, 4), nullable=False  # positive = credit, negative = debit
    )
    reason: Mapped[str] = mapped_column(String(50), nullable=False)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True  # order_id when applicable
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="cash_ledger")

    def __repr__(self) -> str:
        sign = "+" if self.amount >= 0 else ""
        return f"<CashLedger {self.user_id} {sign}{self.amount} [{self.reason}]>"
