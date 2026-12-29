"""In-app notification endpoints."""
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.permissions import IsAuthenticated

from apps.core.responses import ok
from apps.core.views import EnvelopeModelViewSet
from apps.notifications.models import Notification
from apps.notifications.services import NotificationService


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = (
            "id",
            "user",
            "type",
            "channel",
            "title",
            "message",
            "payload",
            "read_status",
            "delivered_at",
            "created_at",
        )
        read_only_fields = fields


class NotificationViewSet(EnvelopeModelViewSet):
    """Users view and manage their own notifications only."""

    queryset = Notification.objects.all()
    serializer_class = NotificationSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("title", "message")
    ordering_fields = ("created_at",)
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user)

    def get_object(self):
        from apps.core.exceptions import ResourceNotFound

        obj = self.get_queryset().filter(id=self.kwargs["pk"]).first()
        if obj is None:
            raise ResourceNotFound("Notification not found.")
        return obj

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        instance.read_status = True
        instance.save(update_fields=["read_status", "updated_at"])
        return ok(NotificationSerializer(instance).data)

    @action(detail=False, methods=["post"])
    def read_all(self, request, pk=None):
        updated = NotificationService.mark_all_read(request.user)
        return ok({"detail": f"{updated} notification(s) marked as read."})