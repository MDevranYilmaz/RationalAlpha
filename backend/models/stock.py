"""
Rational Alpha — Stock, StockPrice, TechnicalIndicator ORM Models
"""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base


# ── BIST-30 Seed Data ──────────────────────────────────────────────────────────
BIST_30_STOCKS: list[dict] = [
    {"ticker": "AEFES.IS", "name": "Anadolu Efes", "sector": "Beverages", "is_bist30": True},
    {"ticker": "AKBNK.IS", "name": "Akbank T.A.Ş.", "sector": "Banking", "is_bist30": True},
    {"ticker": "ASELS.IS", "name": "Aselsan Elektronik Sanayi", "sector": "Defense", "is_bist30": True},
    {"ticker": "ASTOR.IS", "name": "Astor Enerji", "sector": "Energy", "is_bist30": True},
    {"ticker": "BIMAS.IS", "name": "BİM Birleşik Mağazalar", "sector": "Retail", "is_bist30": True},
    {"ticker": "DOAS.IS", "name": "Doğuş Otomotiv", "sector": "Automotive", "is_bist30": True},
    {"ticker": "EKGYO.IS", "name": "Emlak Konut GYO A.Ş.", "sector": "Real Estate", "is_bist30": True},
    {"ticker": "ENKAI.IS", "name": "Enka İnşaat", "sector": "Construction", "is_bist30": True},
    {"ticker": "EREGL.IS", "name": "Ereğli Demir ve Çelik", "sector": "Steel", "is_bist30": True},
    {"ticker": "FROTO.IS", "name": "Ford Otomotiv Sanayi", "sector": "Automotive", "is_bist30": True},
    {"ticker": "GARAN.IS", "name": "Garanti BBVA", "sector": "Banking", "is_bist30": True},
    {"ticker": "GUBRF.IS", "name": "Gübre Fabrikaları", "sector": "Chemicals", "is_bist30": True},
    {"ticker": "ISCTR.IS", "name": "Türkiye İş Bankası A.Ş.", "sector": "Banking", "is_bist30": True},
    {"ticker": "KCHOL.IS", "name": "Koç Holding", "sector": "Conglomerate", "is_bist30": True},
    {"ticker": "KRDMD.IS", "name": "Kardemir Karabük Demir Çelik", "sector": "Steel", "is_bist30": True},
    {"ticker": "MGROS.IS", "name": "Migros Ticaret A.Ş.", "sector": "Retail", "is_bist30": True},
    {"ticker": "PETKM.IS", "name": "Petkim Petrokimya Holding", "sector": "Chemicals", "is_bist30": True},
    {"ticker": "PGSUS.IS", "name": "Pegasus Hava Taşımacılığı", "sector": "Aviation", "is_bist30": True},
    {"ticker": "SAHOL.IS", "name": "Sabancı Holding", "sector": "Conglomerate", "is_bist30": True},
    {"ticker": "SASA.IS", "name": "SASA Polyester Sanayi", "sector": "Chemicals", "is_bist30": True},
    {"ticker": "SISE.IS", "name": "Türkiye Şişe ve Cam Fabrikaları", "sector": "Glass", "is_bist30": True},
    {"ticker": "TAVHL.IS", "name": "TAV Havalimanları Holding", "sector": "Aviation", "is_bist30": True},
    {"ticker": "TCELL.IS", "name": "Turkcell İletişim Hizmetleri", "sector": "Telecom", "is_bist30": True},
    {"ticker": "THYAO.IS", "name": "Türk Hava Yolları A.O.", "sector": "Aviation", "is_bist30": True},
    {"ticker": "TOASO.IS", "name": "Tofaş Türk Otomobil Fabrikası", "sector": "Automotive", "is_bist30": True},
    {"ticker": "TTKOM.IS", "name": "Türk Telekom", "sector": "Telecom", "is_bist30": True},
    {"ticker": "TTRAK.IS", "name": "Türk Traktör", "sector": "Automotive", "is_bist30": True},
    {"ticker": "TUPRS.IS", "name": "Türkiye Petrol Rafinerileri", "sector": "Energy", "is_bist30": True},
    {"ticker": "VAKBN.IS", "name": "Vakıfbank", "sector": "Banking", "is_bist30": True},
    {"ticker": "YKBNK.IS", "name": "Yapı Kredi Bankası", "sector": "Banking", "is_bist30": True},
    # Index for beta calculation
    {"ticker": "XU100.IS", "name": "BIST 100 Index", "sector": "Index", "is_bist30": False},
]


class Stock(Base):
    """BIST stock registry."""

    __tablename__ = "stocks"

    ticker: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_bist30: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    def __repr__(self) -> str:
        return f"<Stock {self.ticker}>"


class StockPrice(Base):
    """
    OHLCV price data hypertable.
    TimescaleDB partitions this by month for fast range queries.
    """

    __tablename__ = "stock_prices"

    ticker: Mapped[str] = mapped_column(String(20), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    open: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    high: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    low: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    close: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class TechnicalIndicator(Base):
    """
    Pre-computed technical indicators per ticker per timestamp.
    Updated by Celery worker after each price refresh.
    """

    __tablename__ = "technical_indicators"

    ticker: Mapped[str] = mapped_column(String(20), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    rsi_14: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    macd: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    macd_signal: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    macd_hist: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    sma_50: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    sma_200: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    bb_upper: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    bb_middle: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    bb_lower: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    atr_14: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    obv: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
