"""Auth + user/RBAC endpoints."""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework_simplejwt.views import TokenRefreshView as BaseTokenRefreshView

from apps.accounts.serializers import (
    ChangePasswordSerializer,
    LoginSerializer,
    RegisterSerializer,
    RoleSerializer,
    UserCreateSerializer,
    UserSerializer,
)
from apps.accounts.services import AuthService, UserService
from apps.core.permissions import IsSuperAdmin
from apps.core.responses import created, ok
from apps.core.views import EnvelopeModelViewSet
from apps.accounts.models import Role, User


@extend_schema(
    request=LoginSerializer,
    responses={200: OpenApiTypes.OBJECT},
    tags=["Auth"],
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_view(request):
    serializer = LoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = AuthService.authenticate(**serializer.validated_data)
    tokens = AuthService.issue_tokens(user)
    return ok({"user": UserSerializer(user).data, "tokens": tokens})


@extend_schema(
    request=RegisterSerializer,
    responses={201: OpenApiTypes.OBJECT},
    tags=["Auth"],
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def register_view(request):
    serializer = RegisterSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = UserService.register_tenant(serializer.validated_data)
    tokens = AuthService.issue_tokens(user)
    return created({"user": UserSerializer(user).data, "tokens": tokens})


@extend_schema(
    request=ChangePasswordSerializer,
    responses={200: OpenApiTypes.OBJECT},
    tags=["Auth"],
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def change_password_view(request):
    serializer = ChangePasswordSerializer(
        data=request.data, context={"request": request}
    )
    serializer.is_valid(raise_exception=True)
    UserService.change_password(request.user, serializer.validated_data["new_password"])
    return ok({"detail": "Password updated successfully."})


@extend_schema(responses={200: UserSerializer}, tags=["Auth"])
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def me_view(request):
    return ok(UserSerializer(request.user).data)


class TokenRefreshView(BaseTokenRefreshView):
    """JWT refresh endpoint wrapped in the standard envelope."""

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        return ok(response.data, status=status.HTTP_200_OK)


class UserViewSet(EnvelopeModelViewSet):
    """Super-admin user management."""

    queryset = User.objects.select_related("role").all()
    serializer_class = UserSerializer
    permission_classes = [IsSuperAdmin]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("name", "email", "phone")
    ordering_fields = ("date_joined", "name", "email")

    def get_serializer_class(self):
        if self.action == "create":
            return UserCreateSerializer
        return UserSerializer

    def create(self, request, *args, **kwargs):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = UserService.provision_staff(
            {**serializer.validated_data, "role": serializer.validated_data["role"]}
        )
        return created(UserSerializer(user).data)


class RoleViewSet(EnvelopeModelViewSet):
    queryset = Role.objects.all()
    serializer_class = RoleSerializer
    permission_classes = [IsSuperAdmin]
    http_method_names = ["get", "post", "patch", "head", "options"]
