from rest_framework import serializers

from .models import Kind


class PushDeviceSerializer(serializers.Serializer):
    token = serializers.RegexField(r'^[A-Za-z0-9_:\-]+$', max_length=4096)


class NotificationSettingsSerializer(serializers.Serializer):
    def get_fields(self):
        return {kind: serializers.BooleanField(required=False) for kind in Kind.values}
