"""
Rational Alpha — FastAPI Application Entry Point
"""

import structlog
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from config import settings
from core.database import engine, Base
from core.events import event_bus

# ── Routers ────────────────────────────────────────────────────────────────────
from api.auth.router import router as auth_router
from api.stocks.router import router as stocks_router
from api.disclosures.router import router as disclosures_router
from api.trading.router import router as trading_router
from api.analytics.router import router as analytics_router
from api.websockets.handlers import router as ws_router
from api.admin.router import router as admin_router

# ── Startup task: seed DB with initial data ────────────────────────────────────
import structlog as _structlog
_seed_logger = _structlog.get_logger("seed")

logger = structlog.get_logger(__name__)


# ── Lifespan (startup / shutdown) ──────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifecycle: connect services on startup, clean up on shutdown."""
    logger.info("🚀 Rational Alpha starting up...", environment=settings.ENVIRONMENT)

    # Connect to Redis event bus
    await event_bus.connect()
    logger.info("✅ Redis event bus connected", url=settings.REDIS_URL)

    yield

    # Graceful shutdown
    await event_bus.disconnect()
    await engine.dispose()
    logger.info("👋 Rational Alpha shut down gracefully")


# ── Rate Limiter ───────────────────────────────────────────────────────────────
limiter = Limiter(key_func=get_remote_address)

# ── FastAPI App ────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Rational Alpha API",
    description=(
        "BIST Financial Analysis & Paper-Trading Simulation System.\n\n"
        "Provides real-time market data, NLP-powered news sentiment, "
        "quantitative analytics, and a virtual trading engine for Borsa Istanbul."
    ),
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# ── Middleware ─────────────────────────────────────────────────────────────────
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ────────────────────────────────────────────────────────────────────
PREFIX = settings.API_PREFIX

app.include_router(auth_router,        prefix=f"{PREFIX}/auth",        tags=["Authentication"])
app.include_router(stocks_router,      prefix=f"{PREFIX}/stocks",      tags=["Market Data"])
app.include_router(disclosures_router, prefix=f"{PREFIX}/disclosures", tags=["News & Disclosures"])
app.include_router(trading_router,     prefix=f"{PREFIX}",             tags=["Paper Trading"])
app.include_router(analytics_router,   prefix=f"{PREFIX}",             tags=["Analytics"])
app.include_router(ws_router,          prefix="/ws",                   tags=["WebSockets"])
app.include_router(admin_router,       prefix=f"{PREFIX}",             tags=["Admin"])


# ── Health Check ───────────────────────────────────────────────────────────────
@app.get("/health", tags=["System"])
async def health_check():
    """System health check endpoint."""
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "version": "0.1.0",
        "environment": settings.ENVIRONMENT,
    }


@app.get("/", tags=["System"])
async def root():
    return {"message": f"Welcome to {settings.APP_NAME} API. See /docs for documentation."}
