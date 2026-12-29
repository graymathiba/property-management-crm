"""Expose the Celery app so tasks are discovered when Django starts."""
try:
    from .celery import app as celery_app
except Exception:  # pragma: no cover - celery is optional at runtime
    celery_app = None

__all__ = ("celery_app",)
