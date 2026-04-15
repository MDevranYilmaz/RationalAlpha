"""
Rational Alpha — Disclosure & DisclosureStock ORM Models
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base


class Disclosure(Base):
    """
    News article or KAP disclosure with NLP-enriched sentiment.
    Sources: KAP, BLOOMBERGHT, DUNYA, EKONOMIST, MYNETFINANS
    """

    __tablename__ = "disclosures"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)  # KAP | BLOOMBERGHT | ...
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    scraped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # NLP results — populated by NLP Pipeline worker
    sentiment_score: Mapped[float | None] = mapped_column(
        Numeric(4, 3), nullable=True  # -1.000 to +1.000
    )
    sentiment_label: Mapped[str | None] = mapped_column(
        String(10), nullable=True  # BULLISH | NEUTRAL | BEARISH
    )

    # Relationships
    matched_stocks: Mapped[list["DisclosureStock"]] = relationship(
        "DisclosureStock", back_populates="disclosure", lazy="select"
    )

    def __repr__(self) -> str:
        return f"<Disclosure [{self.source}] {self.title[:50]}>"


class DisclosureStock(Base):
    """
    Many-to-many mapping between disclosures and matched BIST tickers,
    with a confidence score from the entity matcher.
    """

    __tablename__ = "disclosure_stocks"

    disclosure_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("disclosures.id", ondelete="CASCADE"), primary_key=True
    )
    ticker: Mapped[str] = mapped_column(
        String(20), ForeignKey("stocks.ticker", ondelete="CASCADE"), primary_key=True
    )
    confidence: Mapped[float | None] = mapped_column(
        Numeric(3, 2), nullable=True  # 0.00 – 1.00
    )

    # Relationships
    disclosure: Mapped["Disclosure"] = relationship("Disclosure", back_populates="matched_stocks")
