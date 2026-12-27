from datetime import timedelta

from django.db import models

from apps.core.db_functions import TransactionNow

KEY_MAX_LENGTH = 255
RETENTION = timedelta(days=7)


class IdempotencyKey(models.Model):
    pk = models.CompositePrimaryKey('user', 'key')
    user = models.ForeignKey(
        'accounts.UserAccount', on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='user_uid',
        related_name='+')
    key = models.CharField(max_length=KEY_MAX_LENGTH)
    request_hash = models.CharField(max_length=64)
    response_status = models.PositiveSmallIntegerField()
    response_body = models.JSONField()
    expire_at = models.DateTimeField(db_default=TransactionNow() + RETENTION)

    class Meta:
        db_table = 'users"."idempotency_keys'
        indexes = [models.Index(fields=['expire_at'], name='idempotency_keys_expire_idx')]
