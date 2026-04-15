"""
Rational Alpha — WebSocket Handlers

Endpoints:
  /ws/prices     — Live price stream. Client subscribes to tickers.
  /ws/alerts     — Real-time KAP disclosure + sentiment alerts.
  /ws/portfolio  — Live portfolio P&L for authenticated user.

Protocol:
  Client → Server:  {"action": "subscribe", "tickers": ["GARAN.IS", "THYAO.IS"]}
  Server → Client:  {"type": "price_update", "data": {...}}
                    {"type": "disclosure_alert", "data": {...}}
                    {"type": "portfolio_update", "data": {...}}
                    {"type": "error", "message": "..."}
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import structlog
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from core.events import event_bus
from core.security import decode_token

logger = structlog.get_logger(__name__)

router = APIRouter()


# ── Connection Manager ─────────────────────────────────────────────────────────

class ConnectionManager:
    """Manages active WebSocket connections grouped by ticker subscription."""

    def __init__(self) -> None:
        # ticker → set of (websocket, user_id)
        self._ticker_subs: dict[str, set[WebSocket]] = {}
        # websocket → set of subscribed tickers
        self._ws_tickers: dict[WebSocket, set[str]] = {}
        # websocket → user_id (for portfolio)
        self._user_ws: dict[str, set[WebSocket]] = {}

    def subscribe(self, ws: WebSocket, tickers: list[str]) -> None:
        if ws not in self._ws_tickers:
            self._ws_tickers[ws] = set()
        for ticker in tickers:
            self._ticker_subs.setdefault(ticker, set()).add(ws)
            self._ws_tickers[ws].add(ticker)

    def unsubscribe(self, ws: WebSocket) -> None:
        tickers = self._ws_tickers.pop(ws, set())
        for ticker in tickers:
            self._ticker_subs.get(ticker, set()).discard(ws)

    def register_user(self, user_id: str, ws: WebSocket) -> None:
        self._user_ws.setdefault(user_id, set()).add(ws)

    def unregister_user(self, user_id: str, ws: WebSocket) -> None:
        self._user_ws.get(user_id, set()).discard(ws)

    async def broadcast_price(self, ticker: str, data: dict[str, Any]) -> None:
        subs = self._ticker_subs.get(ticker, set()).copy()
        msg = json.dumps({"type": "price_update", "data": data})
        dead = set()
        for ws in subs:
            try:
                if ws.client_state == WebSocketState.CONNECTED:
                    await ws.send_text(msg)
            except Exception:
                dead.add(ws)
        for ws in dead:
            self.unsubscribe(ws)

    async def broadcast_alert(self, data: dict[str, Any]) -> None:
        """Broadcast disclosure alert to all connected alert subscribers."""
        msg = json.dumps({"type": "disclosure_alert", "data": data})
        all_ws = set(self._ws_tickers.keys())
        dead = set()
        for ws in all_ws:
            try:
                if ws.client_state == WebSocketState.CONNECTED:
                    await ws.send_text(msg)
            except Exception:
                dead.add(ws)
        for ws in dead:
            self.unsubscribe(ws)

    async def send_portfolio_update(self, user_id: str, data: dict[str, Any]) -> None:
        subs = self._user_ws.get(user_id, set()).copy()
        msg = json.dumps({"type": "portfolio_update", "data": data})
        for ws in subs:
            try:
                if ws.client_state == WebSocketState.CONNECTED:
                    await ws.send_text(msg)
            except Exception:
                pass


manager = ConnectionManager()


# ── Background Redis listener ──────────────────────────────────────────────────

async def _redis_price_listener() -> None:
    """Consume market.price_update events from Redis and broadcast via WebSocket."""
    try:
        async for event in event_bus.subscribe("market.price_update"):
            ticker = event.get("ticker")
            if ticker:
                await manager.broadcast_price(ticker, event)
    except Exception as exc:
        logger.error("Redis price listener error", error=str(exc))


async def _redis_alert_listener() -> None:
    """Consume analysis.sentiment_complete events and broadcast as alerts."""
    try:
        async for event in event_bus.subscribe("analysis.sentiment_complete"):
            await manager.broadcast_alert(event)
    except Exception as exc:
        logger.error("Redis alert listener error", error=str(exc))


async def _redis_trade_listener() -> None:
    """Consume trade.order_executed events and send portfolio updates."""
    try:
        async for event in event_bus.subscribe("trade.order_executed"):
            user_id = event.get("user_id")
            if user_id:
                await manager.send_portfolio_update(user_id, event)
    except Exception as exc:
        logger.error("Redis trade listener error", error=str(exc))


# ── WebSocket Endpoints ────────────────────────────────────────────────────────

@router.websocket("/prices")
async def ws_prices(websocket: WebSocket):
    """
    Live price WebSocket.
    Client sends: {"action": "subscribe", "tickers": ["GARAN.IS"]}
    Server sends: {"type": "price_update", "data": {ticker, price, change, ...}}
    """
    await websocket.accept()
    logger.info("WebSocket /prices connected")

    # Start background listener if not running (idempotent per process)
    asyncio.create_task(_redis_price_listener())

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
                if msg.get("action") == "subscribe":
                    tickers = msg.get("tickers", [])
                    manager.subscribe(websocket, tickers)
                    await websocket.send_text(
                        json.dumps({"type": "subscribed", "tickers": tickers})
                    )
                elif msg.get("action") == "unsubscribe":
                    manager.unsubscribe(websocket)
                    await websocket.send_text(json.dumps({"type": "unsubscribed"}))
            except json.JSONDecodeError:
                await websocket.send_text(
                    json.dumps({"type": "error", "message": "Invalid JSON"})
                )
    except WebSocketDisconnect:
        manager.unsubscribe(websocket)
        logger.info("WebSocket /prices disconnected")


@router.websocket("/alerts")
async def ws_alerts(websocket: WebSocket):
    """
    Real-time KAP disclosure alert stream.
    No subscription needed — all alerts are broadcast to all connected clients.
    """
    await websocket.accept()
    logger.info("WebSocket /alerts connected")

    # Register so manager knows this socket exists
    manager.subscribe(websocket, [])

    asyncio.create_task(_redis_alert_listener())

    try:
        while True:
            # Keep connection alive; client can send ping
            raw = await websocket.receive_text()
            if raw == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.unsubscribe(websocket)
        logger.info("WebSocket /alerts disconnected")


@router.websocket("/portfolio")
async def ws_portfolio(websocket: WebSocket, token: str = ""):
    """
    Live portfolio P&L WebSocket. Requires JWT token as query param.
    Usage: ws://host/ws/portfolio?token=<jwt>
    """
    # Authenticate
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")
        if not user_id:
            await websocket.close(code=4001, reason="Unauthorized")
            return
    except Exception:
        await websocket.close(code=4001, reason="Invalid token")
        return

    await websocket.accept()
    logger.info("WebSocket /portfolio connected", user_id=user_id)

    manager.register_user(user_id, websocket)
    asyncio.create_task(_redis_trade_listener())

    try:
        while True:
            raw = await websocket.receive_text()
            if raw == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.unregister_user(user_id, websocket)
        logger.info("WebSocket /portfolio disconnected", user_id=user_id)
