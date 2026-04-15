"""
Rational Alpha — Celery Application

Configured with Redis as both the broker and result backend.
Workers handle: price updates, NLP inference, indicator computation.
"""

from celery import Celery

from config import settings

celery_app = Celery(
    "rational_alpha",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["workers.tasks"],
)

celery_app.conf.update(
    # Serialization
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    # Timezone
    timezone="Europe/Istanbul",
    enable_utc=True,
    # Result expiry (24 hours)
    result_expires=86400,
    # Worker settings
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Beat schedule (imported from schedules.py)
    beat_schedule_filename="celerybeat-schedule",
)

# Import beat schedule
from workers.schedules import BEAT_SCHEDULE  # noqa: E402

celery_app.conf.beat_schedule = BEAT_SCHEDULE
