"""
Rational Alpha — RSS News Scraper

Fetches financial news from Turkish RSS feeds.
Sources: Bloomberg HT, Dünya Gazetesi, Mynet Finans.
Publishes news.new_article events to Redis for NLP processing.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import feedparser
import structlog

from core.events import event_bus

logger = structlog.get_logger(__name__)

SEEN_SET_KEY = "news:seen_articles"

# ── RSS Feed Definitions ───────────────────────────────────────────────────────
RSS_FEEDS: list[dict] = [
    {
        "source": "BLOOMBERGHT",
        "name": "Bloomberg HT",
        "url": "https://www.bloomberght.com/rss",
        "interval_minutes": 5,
    },
    {
        "source": "DUNYA",
        "name": "Dünya Gazetesi",
        "url": "https://www.dunya.com/rss/anasayfa.xml",
        "interval_minutes": 5,
    },
    {
        "source": "MYNETFINANS",
        "name": "Mynet Finans",
        "url": "https://finans.mynet.com/rss/",
        "interval_minutes": 5,
    },
    {
        "source": "EKONOMIST",
        "name": "Ekonomist",
        "url": "https://www.ekonomist.com.tr/feed/",
        "interval_minutes": 15,
    },
]


def _article_id(source: str, url: str) -> str:
    """Stable deduplication ID for an article."""
    key = f"{source}|{url}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _parse_date(entry: feedparser.FeedParserDict) -> str:
    """Extract ISO8601 published date from RSS entry."""
    try:
        if hasattr(entry, "published"):
            dt = parsedate_to_datetime(entry.published)
            return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    return datetime.now(timezone.utc).isoformat()


def _clean_body(entry: feedparser.FeedParserDict) -> str:
    """Extract and clean article body / summary from RSS entry."""
    body = ""
    if hasattr(entry, "content") and entry.content:
        body = entry.content[0].get("value", "")
    elif hasattr(entry, "summary"):
        body = entry.summary or ""

    # Strip HTML tags (simple)
    import re
    body = re.sub(r"<[^>]+>", " ", body)
    return body.strip()[:2000]  # Truncate at 2000 chars


async def scrape_feed(feed_config: dict) -> list[dict]:
    """
    Parse a single RSS feed and return new articles (not yet seen).
    Publishes news.new_article events to Redis.
    """
    source = feed_config["source"]
    url = feed_config["url"]
    new_articles = []

    try:
        parsed = feedparser.parse(url)
        if parsed.bozo and not parsed.entries:
            logger.warning("RSS parse error", source=source, error=str(parsed.bozo_exception))
            return []

        for entry in parsed.entries[:30]:  # Max 30 per feed per scrape
            link = getattr(entry, "link", "") or ""
            if not link:
                continue

            art_id = _article_id(source, link)
            is_seen = await event_bus.set_is_member(SEEN_SET_KEY, art_id)
            if is_seen:
                continue

            article = {
                "id": art_id,
                "source": source,
                "title": getattr(entry, "title", "").strip(),
                "body": _clean_body(entry),
                "url": link,
                "published_at": _parse_date(entry),
            }

            await event_bus.set_add(SEEN_SET_KEY, art_id)
            await event_bus.publish("news.new_article", article)
            new_articles.append(article)

        if new_articles:
            logger.info(
                "New articles published",
                source=source,
                count=len(new_articles),
            )

    except Exception as exc:
        logger.error("RSS scrape failed", source=source, url=url, error=str(exc))

    return new_articles


async def scrape_all_feeds() -> list[dict]:
    """
    Scrape all RSS feeds and return combined new articles.
    Called by Celery beat every 5 minutes.
    """
    all_new = []
    for feed in RSS_FEEDS:
        articles = await scrape_feed(feed)
        all_new.extend(articles)
    return all_new
