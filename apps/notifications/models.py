from django.db import models

from apps.core.db_functions import TransactionNow


class Kind(models.TextChoices):
    RENOVATION_CHANGES = 'renovation_changes'
    RENOVATION_ON_VISIT = 'renovation_on_visit'
    RENOVATION_JOINED = 'renovation_joined'
    RENOVATION_FINISHED = 'renovation_finished'
    DOUBT_ANSWERS = 'doubt_answers'
    PROPOSALS = 'proposals'
    MODERATION = 'moderation'


class PushDevice(models.Model):
    token = models.TextField(primary_key=True)
    user = models.ForeignKey(
        'accounts.UserAccount', on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='user_uid',
        related_name='+')
    seen_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = 'users"."push_devices'
        indexes = [models.Index(fields=['user', '-seen_at'], name='push_devices_user_idx')]


class NotificationMute(models.Model):
    pk = models.CompositePrimaryKey('user', 'kind')
    user = models.ForeignKey(
        'accounts.UserAccount', on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='user_uid',
        related_name='+')
    kind = models.CharField(max_length=32, choices=Kind.choices)

    class Meta:
        db_table = 'users"."notification_mutes'
        constraints = [models.CheckConstraint(condition=models.Q(kind__in=Kind.values), name='notification_mutes_kind_ck')]
