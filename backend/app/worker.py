from celery import Celery
from app.config import settings

# Initialize the Celery application. Redis acts as our message broker (queue manager) 
# and backend (where task completion results are stored temporarily).
celery_app = Celery(
    "alertforge_workers",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL
)

# Apply configuration settings to the Celery system
celery_app.conf.update(
    task_serializer="json",       # Serialize task payloads using JSON formatting
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Direct Celery to look inside app/tasks.py to register all background tasks
    imports=["app.tasks"]
)

# Celery Beat Scheduler: Runs periodic cron-like schedules in the background
celery_app.conf.beat_schedule = {
    "aggregate-storm-alerts-every-60s": {
        "task": "app.tasks.run_storm_summarizer_task",
        "schedule": 60.0,  # Triggers the AI summarizer task once every 60 seconds
    },
}


