import functools
import logging
import re

from django.db import transaction
from drf_yasg import openapi
from rest_framework import status
from rest_framework.response import Response

from apps.auth.permissions import coded_error
from apps.core.errors import server_error

from . import services
from .models import KEY_MAX_LENGTH

logger = logging.getLogger(__name__)

HEADER = 'Idempotency-Key'
_KEY_RE = re.compile(r'[\x21-\x7e]{1,%d}' % KEY_MAX_LENGTH)

ERR_FIND = "Error de base de dades en comprovar si l'enviament és repetit"
ERR_SAVE = "Error de base de dades en desar el resultat de l'enviament"
MSG_INVALID = f'{HEADER} ha de tenir entre 1 i {KEY_MAX_LENGTH} caràcters ASCII sense espais'
MSG_REUSED = f'Aquesta {HEADER} ja s\'ha fet servir per a una altra petició'

IDEMPOTENCY_KEY_PARAM = openapi.Parameter(
    HEADER, openapi.IN_HEADER, type=openapi.TYPE_STRING, required=False,
    description="Opcional. Si es reenvia la mateixa petició amb la mateixa clau abans de 7 dies, es torna la primera "
                "resposta 2xx sense crear res. Amb una ruta o un cos diferents: 422 `idempotency_key_reused`.")


def idempotent(view):
    @functools.wraps(view)
    def wrapper(self, request, *args, **kwargs):
        key = request.headers.get(HEADER)
        if key is None:
            return view(self, request, *args, **kwargs)
        if not _KEY_RE.fullmatch(key):
            return Response(coded_error('idempotency_key_invalid', MSG_INVALID), status=status.HTTP_400_BAD_REQUEST)
        uid = request.user_uid
        digest = services.request_hash(request.path, request.data)
        try:
            stored = services.lock_and_find(uid, key, digest)
        except services.KeyReused:
            return Response(coded_error('idempotency_key_reused', MSG_REUSED),
                            status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except Exception as exc:
            return server_error(ERR_FIND, exc, logger=logger)
        if stored is not None:
            return Response(stored.response_body, status=stored.response_status)

        response = view(self, request, *args, **kwargs)
        if status.is_success(response.status_code):
            try:
                services.save_response(uid, key, digest, response.status_code, response.data)
            except Exception as exc:
                transaction.set_rollback(True)
                return server_error(ERR_SAVE, exc, logger=logger)
        return response

    return wrapper
