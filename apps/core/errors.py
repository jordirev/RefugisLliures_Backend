import logging
import uuid

from rest_framework import status
from rest_framework.response import Response

_default_logger = logging.getLogger(__name__)


def invalid_data(errors):
    return Response({'error': 'Dades invàlides', 'details': errors}, status=status.HTTP_400_BAD_REQUEST)


def not_found(message):
    return Response({'error': message}, status=status.HTTP_404_NOT_FOUND)


def server_error(message, exc=None, *, logger=None):
    error_id = str(uuid.uuid7())
    (logger or _default_logger).error('%s [error_id=%s]', message, error_id, exc_info=exc if exc is not None else True)
    return Response({'error': message, 'error_id': error_id}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
