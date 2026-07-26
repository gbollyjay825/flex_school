from __future__ import annotations

from typing import Any

from rest_framework import serializers


class FlexFeesHandoffRequestSerializer(serializers.Serializer[Any]):
    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise serializers.ValidationError("The request body must be an empty JSON object.")
        if data:
            raise serializers.ValidationError(
                {"unknown_fields": sorted(str(field) for field in data)}
            )
        return {}


class FlexFeesHandoffResponseSerializer(serializers.Serializer[Any]):
    url = serializers.URLField(read_only=True)
