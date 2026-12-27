import logging

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth.permissions import HasProfile, IsSameUser
from apps.core.errors import invalid_data, server_error
from apps.core.swagger.error_responses import (
    ERROR_400_INVALID_DATA,
    ERROR_401_UNAUTHORIZED,
    ERROR_403_FORBIDDEN,
    ERROR_500_INTERNAL_ERROR,
    SUCCESS_204_NO_CONTENT,
)

from . import services
from .serializers import NotificationSettingsSerializer, PushDeviceSerializer

logger = logging.getLogger(__name__)

ERR_DEVICE = 'Error de base de dades en desar el dispositiu'
ERR_SETTINGS = 'Error de base de dades en obtenir els avisos'
ERR_SETTINGS_WRITE = 'Error de base de dades en desar els avisos'

SETTINGS_RESPONSES = {200: openapi.Response(description='Quins avisos vol rebre', schema=NotificationSettingsSerializer),
                      401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN, 500: ERROR_500_INTERNAL_ERROR}


class PushDevicesAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsSameUser]

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=("Desa el token de Firebase Cloud Messaging d'aquest mòbil per rebre-hi notificacions "
                               "(idempotent). Si el token era d'un altre compte, passa a ser d'aquest."),
        request_body=PushDeviceSerializer,
        responses={204: SUCCESS_204_NO_CONTENT, 400: ERROR_400_INVALID_DATA, 401: ERROR_401_UNAUTHORIZED,
                   403: ERROR_403_FORBIDDEN, 500: ERROR_500_INTERNAL_ERROR})
    def put(self, request, uid):
        serializer = PushDeviceSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            services.register_device(uid, serializer.validated_data['token'])
        except Exception as exc:
            return server_error(ERR_DEVICE, exc, logger=logger)
        return Response(status=status.HTTP_204_NO_CONTENT)


class NotificationSettingsAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsSameUser]

    @swagger_auto_schema(tags=['Users'], operation_description='Quins tipus de notificació vol rebre l\'usuari.',
                         responses=SETTINGS_RESPONSES)
    def get(self, request, uid):
        try:
            return Response(services.get_settings(uid))
        except Exception as exc:
            return server_error(ERR_SETTINGS, exc, logger=logger)

    @swagger_auto_schema(tags=['Users'], operation_description='Canvia només els tipus que s\'envien.',
                         request_body=NotificationSettingsSerializer,
                         responses={**SETTINGS_RESPONSES, 400: ERROR_400_INVALID_DATA})
    def patch(self, request, uid):
        serializer = NotificationSettingsSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            return Response(services.update_settings(uid, serializer.validated_data))
        except Exception as exc:
            return server_error(ERR_SETTINGS_WRITE, exc, logger=logger)
