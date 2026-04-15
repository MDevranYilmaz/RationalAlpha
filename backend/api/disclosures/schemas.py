"""Disclosures API schemas."""
from pydantic import BaseModel


class DisclosureSummary(BaseModel):
    id: int
    source: str
    title: str
    url: str | None
    published_at: str
    sentiment_score: float | None
    sentiment_label: str | None
    tickers: list[str]


class DisclosureDetail(DisclosureSummary):
    body: str | None
    matched_stocks: list[dict]


class SentimentTimelineItem(BaseModel):
    published_at: str
    sentiment_score: float
    sentiment_label: str
    title: str
    source: str
