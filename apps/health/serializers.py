from rest_framework import serializers


class HealthCheckResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    message = serializers.CharField()
    firebase = serializers.BooleanField()
    database = serializers.BooleanField()
