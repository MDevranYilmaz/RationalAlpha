"""
Rational Alpha — Order ORM Model

Supports MARKET and LIMIT orders with a full status lifecycle:
PENDING → VALIDATING → OPEN → FILLED / REJECTED / CANCELLED
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, func

if TYPE_CHECKING:
    from .user import User
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("side IN ('BUY', 'SELL')", name="ck_orders_side"),
        CheckConstraint("order_type IN ('MARKET', 'LIMIT')", name="ck_orders_type"),
        CheckConstraint(
            "status IN ('PENDING','VALIDATING','OPEN','FILLED','PARTIALLY_FILLED','CANCELLED','REJECTED')",
            name="ck_orders_status",
        ),
        CheckConstraint("quantity > 0", name="ck_orders_quantity_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ticker: Mapped[str] = mapped_column(
        String(20),
        ForeignKey("stocks.ticker", ondelete="RESTRICT"),
        nullable=False,
    )
    side: Mapped[str] = mapped_column(String(4), nullable=False)      # BUY | SELL
    order_type: Mapped[str] = mapped_column(String(10), nullable=False)  # MARKET | LIMIT
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    limit_price: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    filled_price: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    filled_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    commission: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    bsmv: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="orders")

    def __repr__(self) -> str:
        return f"<Order {self.side} {self.quantity}x{self.ticker} [{self.status}]>"
