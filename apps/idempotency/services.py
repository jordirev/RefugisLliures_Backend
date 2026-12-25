"""Buscar i desar respostes per clau d'idempotència. Tot passa a la transacció de la petició (`ATOMIC_REQUESTS`)."""
import hashlib
import json
from typing import Optional

from django.db import connection
from django.db.models.functions import Now
from rest_framework.renderers import JSONRenderer

from apps.core.rls import system_context

from .models import IdempotencyKey

PURGE_BATCH = 100

_PURGE_SQL = """
DELETE FROM users.idempotency_keys
 WHERE (user_uid, key) IN (SELECT user_uid, key FROM users.idempotency_keys
                            WHERE expire_at <= now() ORDER BY expire_at LIMIT %s FOR UPDATE SKIP LOCKED)
"""


class KeyReused(Exception):
    """La clau ja s'ha fet servir per a una altra petició (ruta o cos diferents)."""


def request_hash(path: str, data) -> str:
    """Empremta de la ruta i el cos ja interpretat (l'ordre de les claus i els espais del JSON no hi compten)."""
    body = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(f'{path}\n{body}'.encode('utf-8', 'surrogatepass')).hexdigest()


def lock_and_find(uid: str, key: str, digest: str) -> Optional[IdempotencyKey]:
    """
    La resposta desada d'aquesta clau, o `None` si el POST s'ha de fer. Abans agafa un bloqueig fins al final de la
    transacció: si la mateixa petició arriba dues vegades alhora, la segona espera i troba la resposta de la primera.
    """
    with connection.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [f'idempotency:{uid}:{key}'])
    stored = IdempotencyKey.objects.filter(user_id=uid, key=key, expire_at__gt=Now()).first()
    if stored is not None and stored.request_hash != digest:
        raise KeyReused()
    return stored


def save_response(uid: str, key: str, digest: str, status: int, data) -> None:
    """Desa la resposta d'un POST acabat de fer i, de passada, esborra unes quantes claus caducades de tothom."""
    IdempotencyKey.objects.filter(user_id=uid, key=key).delete()        # si n'hi ha cap, és caducada
    IdempotencyKey.objects.create(user_id=uid, key=key, request_hash=digest, response_status=status,
                                  response_body=json.loads(JSONRenderer().render(data)))
    with system_context(), connection.cursor() as cur:
        cur.execute(_PURGE_SQL, [PURGE_BATCH])
