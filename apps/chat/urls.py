from django.urls import path

from apps.chat import views

urlpatterns = [
    path("chat/conversations/", views.conversations_view, name="chat-conversations"),
    path(
        "chat/rooms/with/<uuid:peer_id>/",
        views.room_with_peer_view,
        name="chat-room-with-peer",
    ),
    path(
        "chat/rooms/<str:room_id>/messages/",
        views.room_messages_view,
        name="chat-room-messages",
    ),
    path(
        "chat/rooms/<str:room_id>/read/",
        views.room_read_view,
        name="chat-room-read",
    ),
    path("chat/messages/", views.send_message_view, name="chat-send-message"),
    path(
        "chat/messages/<uuid:message_id>/reaction/",
        views.reaction_view,
        name="chat-reaction",
    ),
    path("chat/users/", views.search_users_view, name="chat-search-users"),
    path("chat/profile/me/", views.my_profile_view, name="chat-profile-me"),
]