"""
Rational Alpha — Redis Pub/Sub Event Bus

Thin async wrapper around redis.asyncio that manages publish/subscribe
channels for inter-service communication.

Channels:
  kap.new_disclosure        — KAP Watcher → NLP Pipeline
  news.new_article          — News Scraper → NLP Pipeline
  analysis.sentiment_complete — NLP → Prediction Aggregator / API WebSocket
  market.price_update       — yfinance fetcher → Analytics / API WebSocket
  trade.order_executed      — Paper Trading → Portfolio Service / API WebSocket
"""

import json
from collections.abc import AsyncGenerator
from typing import Any

import structlog
import redis.asyncio as aioredis

from config import settings

logger = structlog.get_logger(__name__)


class EventBus:
    """Async Redis Pub/Sub event bus."""

    def __init__(self) -> None:
        self._client: aioredis.Redis | None = None

    # ── Lifecycle ──────────────────────────────────────────────────────────────
    async def connect(self) -> None:
        """Connect to Redis."""
        self._client = await aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
        )
        logger.info("EventBus connected", url=settings.REDIS_URL)

    async def disconnect(self) -> None:
        """Close Redis connection."""
        if self._client:
            await self._client.aclose()
            self._client = None
        logger.info("EventBus disconnected")

    @property
    def client(self) -> aioredis.Redis:
        if self._client is None:
            raise RuntimeError("EventBus not connected. Call connect() first.")
        return self._client

    # ── Publish ────────────────────────────────────────────────────────────────
    async def publish(self, channel: str, payload: dict[str, Any]) -> None:
        """Serialize payload to JSON and publish to a channel."""
        message = json.dumps(payload, default=str)
        await self.client.publish(channel, message)
        logger.debug("Event published", channel=channel)

    # ── Subscribe ──────────────────────────────────────────────────────────────
    async def subscribe(self, *channels: str) -> AsyncGenerator[dict[str, Any], None]:
        """
        Async generator that yields deserialized messages from the given channels.

        Usage:
            async for event in event_bus.subscribe("kap.new_disclosure"):
                handle(event)
        """
        pubsub = self.client.pubsub()
        await pubsub.subscribe(*channels)
        logger.info("Subscribed to channels", channels=channels)

        try:
            async for raw_message in pubsub.listen():
                if raw_message["type"] == "message":
                    try:
                        yield json.loads(raw_message["data"])
                    except (json.JSONDecodeError, KeyError) as exc:
                        logger.warning("Malformed event payload", error=str(exc))
        finally:
            await pubsub.unsubscribe(*channels)
            await pubsub.aclose()

    # ── Cache helpers (simple get/set/delete) ──────────────────────────────────
    async def cache_set(self, key: str, value: Any, ttl: int | None = None) -> None:
        """Store a value in Redis cache. TTL in seconds."""
        serialized = json.dumps(value, default=str)
        if ttl:
            await self.client.setex(key, ttl, serialized)
        else:
            await self.client.set(key, serialized)

    async def cache_get(self, key: str) -> Any | None:
        """Retrieve a cached value. Returns None if missing."""
        raw = await self.client.get(key)
        if raw is None:
            return None
        return json.loads(raw)

    async def cache_delete(self, key: str) -> None:
        await self.client.delete(key)

    async def set_add(self, key: str, *values: str) -> None:
        """Add members to a Redis set (used for disclosure deduplication)."""
        await self.client.sadd(key, *values)

    async def set_is_member(self, key: str, value: str) -> bool:
        """Check if a value exists in a Redis set."""
        return bool(await self.client.sismember(key, value))


# ── Singleton ──────────────────────────────────────────────────────────────────
event_bus = EventBus()
