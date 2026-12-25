"""`users.idempotency_keys`: la resposta d'un POST ja fet, per tornar-la si l'app el reenvia amb la mateixa clau."""
from datetime import timedelta

from django.db import models

from apps.core.db_functions import TransactionNow

KEY_MAX_LENGTH = 255
RETENTION = timedelta(days=7)           # el mateix que l'app conserva la clau per reintentar


class IdempotencyKey(models.Model):
    """
    PK composta `(user_uid, key)`: la clau la tria el client i dos usuaris poden tenir la mateixa. La fila només
    existeix si el POST va acabar en 2xx. `response_body` pot dur dades personals: privada per RLS, cau amb el compte
    (`ON DELETE CASCADE`) i caduca a `expire_at`.
    """

    pk = models.CompositePrimaryKey('user', 'key')
    user = models.ForeignKey(
        'accounts.UserAccount', on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='user_uid',
        related_name='+')
    key = models.CharField(max_length=KEY_MAX_LENGTH)
    request_hash = models.CharField(max_length=64)          # SHA-256 (hex) de la ruta i el cos
    response_status = models.PositiveSmallIntegerField()
    response_body = models.JSONField()
    expire_at = models.DateTimeField(db_default=TransactionNow() + RETENTION)

    class Meta:
        db_table = 'users"."idempotency_keys'
        indexes = [models.Index(fields=['expire_at'], name='idempotency_keys_expire_idx')]      # neteja
