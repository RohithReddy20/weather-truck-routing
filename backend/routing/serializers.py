from __future__ import annotations

from datetime import datetime, timezone

from rest_framework import serializers

from .geometry import ALLOWED_INTERVALS_MILES
from .services import AnalyzeParams, Location

MAX_LOAD_LBS = 80_000


class LocationField(serializers.Field):
    """Accepts ``{"lat", "lon", "label"?}`` or a free-text place name to geocode."""

    default_error_messages = {
        "invalid": "Provide an object with numeric 'lat' and 'lon' (and optional 'label'), or a place name string.",
        "range": "Coordinates out of range: lat must be within ±90 and lon within ±180.",
        "blank": "Location must not be blank.",
    }

    def to_internal_value(self, data):
        if isinstance(data, str):
            text = data.strip()
            if not text:
                self.fail("blank")
            return text[:200]
        if not isinstance(data, dict):
            self.fail("invalid")
        lat, lon = data.get("lat"), data.get("lon")
        if lat is None or lon is None:
            label = str(data.get("label") or "").strip()
            if label:
                return label[:200]  # label only: geocode it
            self.fail("invalid")
        try:
            lat_f, lon_f = float(lat), float(lon)
        except (TypeError, ValueError):
            self.fail("invalid")
        if isinstance(lat, bool) or isinstance(lon, bool):
            self.fail("invalid")
        if not (-90 <= lat_f <= 90 and -180 <= lon_f <= 180):
            self.fail("range")
        label = str(data.get("label") or f"{lat_f:.4f}, {lon_f:.4f}")[:200]
        return Location(lat_f, lon_f, label)

    def to_representation(self, value):
        return value.as_dict() if isinstance(value, Location) else value


class AnalyzeRequestSerializer(serializers.Serializer):
    origin = LocationField()
    destination = LocationField()
    departure_time = serializers.DateTimeField(required=False, default_timezone=timezone.utc)
    load_weight_lbs = serializers.IntegerField(min_value=0, max_value=MAX_LOAD_LBS)
    interval_miles = serializers.IntegerField()

    def validate_interval_miles(self, value: int) -> int:
        if value not in ALLOWED_INTERVALS_MILES:
            raise serializers.ValidationError(
                f"interval_miles must be one of {sorted(ALLOWED_INTERVALS_MILES)}."
            )
        return value

    def to_params(self) -> AnalyzeParams:
        data = self.validated_data
        departure = data.get("departure_time") or datetime.now(timezone.utc)
        if departure.tzinfo is None:
            departure = departure.replace(tzinfo=timezone.utc)
        return AnalyzeParams(
            origin=data["origin"],
            destination=data["destination"],
            departure=departure.astimezone(timezone.utc),
            load_weight_lbs=data["load_weight_lbs"],
            interval_miles=data["interval_miles"],
        )


class GeocodeQuerySerializer(serializers.Serializer):
    q = serializers.CharField(min_length=2, max_length=200, trim_whitespace=True)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=10, default=6)
