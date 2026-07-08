from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "ledgerdrift",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.task_track_started = True

# Section 9: reconciliation runs are idempotent, so a scheduled re-run never
# creates duplicate recovery cases.
celery_app.conf.beat_schedule = {
    "daily-reconciliation": {
        "task": "app.workers.tasks.run_reconciliation_for_all_customers",
        "schedule": crontab(hour=2, minute=0),
    }
}
