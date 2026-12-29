"""Serializers for authentication and user/RBAC management."""
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.accounts.models import Role, Tenant, User, UserStatus


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ("id", "name", "description", "created_at", "updated_at")
        read_only_fields = ("id", "created_at", "updated_at")


class UserSerializer(serializers.ModelSerializer):
    role_name = serializers.CharField(source="role.name", read_only=True)
    tenant_id = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "name",
            "email",
            "role",
            "role_name",
            "status",
            "phone",
            "avatar",
            "is_active",
            "last_login",
            "date_joined",
            "tenant_id",
        )
        read_only_fields = ("id", "last_login", "date_joined", "tenant_id")

    def get_tenant_id(self, obj) -> str | None:
        profile = getattr(obj, "tenant_profile", None)
        return str(profile.id) if profile else None


class UserCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, validators=[validate_password])
    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all())

    class Meta:
        model = User
        fields = ("id", "name", "email", "password", "role", "status", "phone")
        read_only_fields = ("id",)

    def create(self, validated_data):
        password = validated_data.pop("password")
        return User.objects.create_user(password=password, **validated_data)


class TenantSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = Tenant
        fields = (
            "id",
            "user",
            "personal_info",
            "contact_info",
            "kyc_documents",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class RegisterSerializer(serializers.Serializer):
    """Self-service tenant registration (creates a User + Tenant profile)."""

    name = serializers.CharField(max_length=255)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, validators=[validate_password])
    phone = serializers.CharField(required=False, allow_blank=True)
    personal_info = serializers.JSONField(required=False, default=dict)
    contact_info = serializers.JSONField(required=False, default=dict)

    def validate_email(self, value):
        if User.objects.filter(email=value.lower()).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value.lower()


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(
        write_only=True, validators=[validate_password]
    )

    def validate_current_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value
