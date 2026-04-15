"""
Rational Alpha — KAP Watcher (Playwright-based)

Polls KAP (Kamuyu Aydınlatma Platformu) for new public disclosures.
KAP requires JavaScript rendering — Playwright headless browser used.

Rate limiting: max 2 req/s, polite User-Agent.
Deduplication: Redis set tracks seen disclosure IDs.
On new disclosure: publishes kap.new_disclosure event to Redis.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
from typing import Any

import structlog

from config import settings
from core.events import event_bus

logger = structlog.get_logger(__name__)

KAP_BASE_URL = "https://kap.org.tr"
KAP_DISCLOSURES_URL = f"{KAP_BASE_URL}/tr/bildirim-sorgu"
SEEN_SET_KEY = "kap:seen_disclosures"
USER_AGENT = (
    "Mozilla/5.0 (compatible; RationalAlpha/1.0; "
    "+https://github.com/rational-alpha; respectful-bot)"
)


def _disclosure_id(item: dict[str, Any]) -> str:
    """Generate a stable ID for a disclosure to detect duplicates."""
    key = f"{item.get('title', '')}|{item.get('company', '')}|{item.get('published_at', '')}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


async def _extract_disclosures(page: Any) -> list[dict[str, Any]]:
    """
    Parse the KAP disclosures page and extract disclosure items.
    Returns a list of dicts with: title, company, ticker, published_at, url, disclosure_type
    """
    items = []
    try:
        # Wait for the disclosure table to render
        await page.wait_for_selector(".disclosure-table, .bildirim-listesi, table", timeout=15000)

        # Try multiple selectors for different KAP layouts
        rows = await page.query_selector_all(
            "table tbody tr, .bildirim-row, [data-disclosure-id]"
        )

        for row in rows[:50]:  # Limit to 50 most recent
            try:
                title_el = await row.query_selector(
                    "td:nth-child(2), .disclosure-title, .bildirim-baslik"
                )
                company_el = await row.query_selector(
                    "td:nth-child(1), .company-name, .sirket-adi"
                )
                date_el = await row.query_selector(
                    "td:nth-child(4), .disclosure-date, .tarih"
                )
                link_el = await row.query_selector("a")

                title = await title_el.inner_text() if title_el else ""
                company = await company_el.inner_text() if company_el else ""
                date_str = await date_el.inner_text() if date_el else ""
                href = await link_el.get_attribute("href") if link_el else ""

                if not title.strip():
                    continue

                item = {
                    "title": title.strip(),
                    "company": company.strip(),
                    "published_at": date_str.strip(),
                    "url": f"{KAP_BASE_URL}{href}" if href and href.startswith("/") else href,
                    "source": "KAP",
                }
                items.append(item)
            except Exception:
                continue
    except Exception as exc:
        logger.warning("KAP page parsing error", error=str(exc))

    return items


async def poll_once() -> list[dict[str, Any]]:
    """
    Single poll of KAP disclosures page.
    Returns list of new (unseen) disclosures published to Redis.
    """
    try:
        from playwright.async_api import async_playwright  # noqa: PLC0415
    except ImportError:
        logger.error("Playwright not installed. Run: playwright install chromium")
        return []

    new_items = []

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=USER_AGENT,
                locale="tr-TR",
                extra_http_headers={"Accept-Language": "tr-TR,tr;q=0.9"},
            )
            page = await context.new_page()

            await page.goto(KAP_DISCLOSURES_URL, wait_until="networkidle", timeout=30000)

            # Respectful delay
            await asyncio.sleep(1.5)

            items = await _extract_disclosures(page)
            await browser.close()

        for item in items:
            disc_id = _disclosure_id(item)
            is_seen = await event_bus.set_is_member(SEEN_SET_KEY, disc_id)
            if not is_seen:
                await event_bus.set_add(SEEN_SET_KEY, disc_id)
                item["id"] = disc_id

                # Publish to Redis for NLP pipeline to consume
                await event_bus.publish("kap.new_disclosure", item)
                new_items.append(item)
                logger.info(
                    "New KAP disclosure published",
                    company=item.get("company"),
                    title=item.get("title", "")[:60],
                )

    except Exception as exc:
        logger.error("KAP watcher poll failed", error=str(exc))

    return new_items


async def run_watcher(poll_interval_seconds: int | None = None) -> None:  # pragma: no cover
    """
    Continuous watcher loop. Normally invoked by Celery beat,
    but can also be run standalone for testing.
    """
    interval = poll_interval_seconds or settings.KAP_POLL_INTERVAL_SECONDS
    logger.info("KAP Watcher started", poll_interval=interval)

    while True:
        new = await poll_once()
        if new:
            logger.info("KAP: found new disclosures", count=len(new))
        await asyncio.sleep(interval)
