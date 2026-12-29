"""Reusable view mixins that wrap DRF responses in the API envelope."""
from django.core.cache import cache
from django.core.exceptions import ObjectDoesNotExist
from django.db import connections
from django.db.utils import OperationalError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from apps.core.responses import created, ok


class EnvelopeModelViewSet(viewsets.ModelViewSet):
    """A ModelViewSet whose CRUD actions always return the standard envelope."""

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = self.get_serializer(queryset, many=True)
        return ok(serializer.data)

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        return ok(serializer.data)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        return created(serializer.data)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(
            instance, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return ok(serializer.data)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        self.perform_destroy(instance)
        return ok({"detail": "Resource deleted successfully."})


class HealthView(APIView):
    """Unauthenticated liveness/readiness probe used by load balancers."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["Health"])
    def get(self, request):
        checks = {"database": "ok", "cache": "ok"}
        healthy = True
        try:
            connections["default"].cursor().close()
        except OperationalError:
            checks["database"] = "error"
            healthy = False
        try:
            cache.set("__healthcheck__", "1", 5)
            if cache.get("__healthcheck__") != "1":
                raise RuntimeError("cache round-trip failed")
        except Exception:
            checks["cache"] = "error"
        return ok(
            {
                "status": "healthy" if healthy else "unhealthy",
                "checks": checks,
            },
            status=200 if healthy else 503,
        )
