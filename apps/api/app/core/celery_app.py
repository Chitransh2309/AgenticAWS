from celery import Celery

from app.core.config import settings

celery_app = Celery("agentic_aws", broker=settings.REDIS_URL, backend=settings.REDIS_URL)

# Task modules register their @celery_app.task-decorated functions on import;
# listing them here (rather than importing directly at module top-level)
# avoids a circular import, since those modules import `celery_app` from here.
celery_app.conf.imports = ("app.tasks.approvals", "app.tasks.ec2_waiter")

# Approval-expiry sweep (plan §5 step 4, §15) -- see app/tasks/approvals.py.
celery_app.conf.beat_schedule = {
    "expire-stale-approvals": {
        "task": "app.tasks.approvals.sweep_expired_approvals",
        "schedule": 60.0,
    },
}
