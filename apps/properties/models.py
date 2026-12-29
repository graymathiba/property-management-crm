"""Property and Unit models (PROPERTIES, UNITS)."""
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from decimal import Decimal

from apps.core.models import SoftDeleteModel, TimeStampedModel


class UnitStatus(models.TextChoices):
    OCCUPIED = "occupied", "Occupied"
    VACANT = "vacant", "Vacant"
    MAINTENANCE = "maintenance", "Maintenance"
    RESERVED = "reserved", "Reserved"


class UnitType(models.TextChoices):
    APARTMENT = "apartment", "Apartment"
    OFFICE = "office", "Office"
    HOUSE = "house", "House"
    SHOP = "shop", "Shop"
    WAREHOUSE = "warehouse", "Warehouse"
    OTHER = "other", "Other"


class Property(SoftDeleteModel):
    """PROPERTIES table. Owned/managed by a property manager; has many units."""

    name = models.CharField(max_length=255, db_index=True)
    address_line = models.CharField(max_length=255)
    city = models.CharField(max_length=120, blank=True)
    state = models.CharField(max_length=120, blank=True)
    country = models.CharField(max_length=120, blank=True)
    postal_code = models.CharField(max_length=32, blank=True)
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    description = models.TextField(blank=True)
    attributes = models.JSONField(
        default=dict, blank=True, help_text="Flexible property specs/facilities."
    )
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="managed_properties",
    )

    class Meta:
        db_table = "properties"
        ordering = ("name",)
        verbose_name_plural = "properties"
        indexes = [models.Index(fields=["manager", "is_deleted"])]

    def __str__(self) -> str:
        return self.name


class Unit(TimeStampedModel):
    """UNITS table. Belongs to a property; referenced by leases and tickets."""

    property = models.ForeignKey(
        Property, on_delete=models.CASCADE, related_name="units"
    )
    unit_number = models.CharField(max_length=64)
    type = models.CharField(
        max_length=20, choices=UnitType.choices, default=UnitType.APARTMENT
    )
    rent_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    status = models.CharField(
        max_length=20, choices=UnitStatus.choices, default=UnitStatus.VACANT
    )
    bedrooms = models.PositiveSmallIntegerField(default=0)
    bathrooms = models.PositiveSmallIntegerField(default=0)
    area_sqft = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    attributes = models.JSONField(default=dict, blank=True)
    photos = models.JSONField(default=list, blank=True)
    documents = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = "units"
        ordering = ("property", "unit_number")
        unique_together = ("property", "unit_number")
        indexes = [models.Index(fields=["property", "status"])]

    def __str__(self) -> str:
        return f"{self.property.name} - {self.unit_number}"
