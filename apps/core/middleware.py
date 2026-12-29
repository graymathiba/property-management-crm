"""Request logging middleware for latency + audit trails."""
import logging
import time
import uuid

logger = logging.getLogger("apps.request")


class RequestLoggingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.request_id = request_id
        started = time.perf_counter()

        response = self.get_response(request)

        duration_ms = (time.perf_counter() - started) * 1000
        user = getattr(request, "user", None)
        user_repr = (
            str(user.id) if user is not None and user.is_authenticated else "anonymous"
        )
        logger.info(
            "%s %s -> %s in %.1fms user=%s request_id=%s",
            request.method,
            request.path,
            response.status_code,
            duration_ms,
            user_repr,
            request_id,
        )
        response["X-Request-ID"] = request_id
        return response
