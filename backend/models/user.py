"""
Rational Alpha — User ORM Model
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Numeric, String, func

if TYPE_CHECKING:
    from .order import Order
    from .position import CashLedger, Position
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    initial_capital: Mapped[float] = mapped_column(
        Numeric(15, 2), nullable=False, default=1_000_000.00
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    orders: Mapped[list["Order"]] = relationship("Order", back_populates="user", lazy="select")
    positions: Mapped[list["Position"]] = relationship(
        "Position", back_populates="user", lazy="select"
    )
    cash_ledger: Mapped[list["CashLedger"]] = relationship(
        "CashLedger", back_populates="user", lazy="select"
    )

    def __repr__(self) -> str:
        return f"<User {self.email}>"
