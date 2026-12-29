"""Celery application for scheduled/background jobs.

Worker:

    & ".venv\\Scripts\\celery.exe" -A config worker -l info

Beat (scheduler):

    & ".venv\\Scripts\\celery.exe" -A config beat -l info
"""
import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("property_crm")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    "mark-expired-leases": {
        "task": "apps.leasing.tasks.mark_expired_leases",
        "schedule": crontab(hour=0, minute=30),
    },
    "refresh-overdue-invoices": {
        "task": "apps.leasing.tasks.refresh_overdue_invoices",
        "schedule": crontab(hour=1, minute=0),
    },
    "lease-expiry-alerts": {
        "task": "apps.leasing.tasks.send_lease_expiry_alerts",
        "schedule": crontab(hour=6, minute=0),
    },
    "rent-reminders": {
        "task": "apps.leasing.tasks.send_rent_reminders",
        "schedule": crontab(hour=7, minute=0),
    },
    "appointment-reminders": {
        "task": "apps.scheduling.tasks.send_appointment_reminders",
        "schedule": crontab(minute=0),
    },
}
