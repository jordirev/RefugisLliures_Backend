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
    pass


def request_hash(path: str, data) -> str:
    body = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(f'{path}\n{body}'.encode('utf-8', 'surrogatepass')).hexdigest()


def lock_and_find(uid: str, key: str, digest: str) -> Optional[IdempotencyKey]:
    with connection.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [f'idempotency:{uid}:{key}'])
    stored = IdempotencyKey.objects.filter(user_id=uid, key=key, expire_at__gt=Now()).first()
    if stored is not None and stored.request_hash != digest:
        raise KeyReused()
    return stored


def save_response(uid: str, key: str, digest: str, status: int, data) -> None:
    IdempotencyKey.objects.filter(user_id=uid, key=key).delete()
    IdempotencyKey.objects.create(user_id=uid, key=key, request_hash=digest, response_status=status,
                                  response_body=json.loads(JSONRenderer().render(data)))
    with system_context(), connection.cursor() as cur:
        cur.execute(_PURGE_SQL, [PURGE_BATCH])
