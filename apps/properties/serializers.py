"""Serializers for Properties & Units."""
from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.serializers import UserSerializer
from apps.properties.models import Property, Unit


class UnitSerializer(serializers.ModelSerializer):
    property_name = serializers.CharField(source="property.name", read_only=True)

    class Meta:
        model = Unit
        fields = (
            "id",
            "property",
            "property_name",
            "unit_number",
            "type",
            "rent_amount",
            "status",
            "bedrooms",
            "bathrooms",
            "area_sqft",
            "attributes",
            "photos",
            "documents",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if "property" in attrs and "unit_number" in attrs:
            qs = Unit.objects.filter(
                property=attrs["property"], unit_number=attrs["unit_number"]
            )
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {"unit_number": "A unit with this number already exists in the property."}
                )
        return attrs


class UnitWriteSerializer(UnitSerializer):
    """Write payload for the nested ``properties/{id}/units`` endpoint.

    The ``property`` key is injected by the service layer from the URL, so it is
    marked as read-only here to prevent clients overriding it.
    """

    property = serializers.PrimaryKeyRelatedField(read_only=True)


class PropertySerializer(serializers.ModelSerializer):
    manager = UserSerializer(read_only=True)
    manager_id = serializers.PrimaryKeyRelatedField(
        source="manager",
        queryset=User.objects.none(),
        write_only=True,
        required=False,
    )
    units_count = serializers.SerializerMethodField()

    class Meta:
        model = Property
        fields = (
            "id",
            "name",
            "address_line",
            "city",
            "state",
            "country",
            "postal_code",
            "latitude",
            "longitude",
            "description",
            "attributes",
            "manager",
            "manager_id",
            "units_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def get_units_count(self, obj) -> int:
        return obj.units.count()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "manager_id" in self.fields:
            self.fields["manager_id"].queryset = self.context.get(
                "assignable_managers"
            ) or Property.objects.none()


class PropertyWithUnitsSerializer(PropertySerializer):
    """Detail payload including nested units."""

    units = UnitSerializer(many=True, read_only=True)

    class Meta(PropertySerializer.Meta):
        fields = PropertySerializer.Meta.fields + ("units",)