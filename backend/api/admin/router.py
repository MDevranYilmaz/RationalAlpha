"""
Rational Alpha — Management Commands (seed, health-check helpers)
Exposed at /api/v1/admin/* (local-only, no auth for MVP simplicity)
"""
from fastapi import APIRouter
from sqlalchemy import text

router = APIRouter()


@router.post("/admin/seed-prices")
async def seed_prices():
    """
    Trigger a one-time historical price seed for all BIST-30 tickers.
    Run this once after initial `docker compose up`.
    This is a long-running operation (~2-3 minutes); check logs for progress.
    """
    from workers.tasks import task_fetch_prices
    task_fetch_prices.delay()
    return {"message": "Historical price seed task queued. Check Celery worker logs."}


@router.get("/admin/status")
async def system_status():
    """Quick system status without auth."""
    return {
        "api": "healthy",
        "note": "Check /health for full status",
    }
