"""WebSocket authentication middleware.

GryChat validates a Firebase token in the socket handshake. Here we validate a
simplejwt access token passed as a query parameter (``?token=``), which is the
practical way for mobile clients to hand credentials to a WebSocket.
"""
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser


@database_sync_to_async
def _resolve_user(token: str):
    try:
        from rest_framework_simplejwt.tokens import AccessToken, TokenError

        from apps.accounts.models import User

        access = AccessToken(token)
        user = User.objects.select_related("role").filter(
            id=access["user_id"], is_active=True
        ).first()
        return user or AnonymousUser()
    except (TokenError, KeyError):
        return AnonymousUser()


class JwtAuthMiddleware:
    """Populate ``scope['chat_user']`` from the JWT in the query string."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        query = parse_qs(scope.get("query_string", b"").decode("utf-8"))
        token = (query.get("token") or [None])[0]
        user = await _resolve_user(token) if token else AnonymousUser()
        if scope.get("user") is None:
            scope["user"] = user
        scope["chat_user"] = user
        return await self.inner(scope, receive, send)