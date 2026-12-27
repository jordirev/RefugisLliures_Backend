from datetime import timedelta

from django.db import models
from django.db.models import F, Q, Value

from apps.accounts.models import UserAccount
from apps.core.db_functions import UUIDV7, TransactionNow

RETENTION = timedelta(days=365)


class AuditLog(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    actor = models.ForeignKey(
        UserAccount, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='actor_uid', related_name='+')
    subject = models.ForeignKey(
        UserAccount, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='subject_uid', related_name='+')
    action = models.CharField(max_length=48)
    target_type = models.CharField(max_length=32, null=True, blank=True)
    target_id = models.CharField(max_length=500, null=True, blank=True)
    metadata = models.JSONField(db_default=Value({}, output_field=models.JSONField()))
    created_at = models.DateTimeField(db_default=TransactionNow())
    expire_at = models.DateTimeField(db_default=TransactionNow() + RETENTION)
    legal_hold = models.BooleanField(db_default=False)

    class Meta:
        db_table = 'audit"."audit_logs'
        constraints = [
            models.CheckConstraint(condition=Q(action__regex=r'^[a-z_]+\.[a-z_]+$'), name='audit_logs_action_ck'),
            models.CheckConstraint(condition=Q(expire_at__gt=F('created_at')), name='audit_logs_expire_ck'),
        ]
        indexes = [
            models.Index(fields=['expire_at'], name='audit_logs_expire_idx'),
            models.Index(fields=['actor', '-created_at'], name='audit_logs_actor_idx'),
            models.Index(fields=['subject'], name='audit_logs_subject_idx', condition=Q(subject__isnull=False)),
        ]

    def __str__(self):
        return f'AuditLog {self.pk} {self.action}'
