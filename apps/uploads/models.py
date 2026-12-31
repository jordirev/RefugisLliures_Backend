from datetime import timedelta

from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual

from apps.accounts.models import UserAccount
from apps.core.db_functions import UUIDV7, TransactionNow
from apps.experiences.models import Experience
from apps.refuges.models import Refuge
from apps.renovations.models import Renovation

RETENTION = timedelta(days=1)       # el mateix que el lifecycle de `quarantine/` a R2


class UploadTarget(models.TextChoices):
    REFUGE = 'refuge'
    EXPERIENCE = 'experience'
    RENOVATION = 'renovation'
    AVATAR = 'avatar'


class UploadStatus(models.TextChoices):
    PENDING = 'pending'
    CONFIRMED = 'confirmed'
    FAILED = 'failed'


class UploadFailureReason(models.TextChoices):
    MISSING_OBJECT = 'missing_object'
    TOO_LARGE = 'too_large'
    INVALID_TYPE = 'invalid_type'
    PROCESSING_ERROR = 'processing_error'
    MODERATION_BLOCKED = 'moderation_blocked'


def _shape_check():
    refuge, experience, renovation = (Q(**{f'{name}__isnull': False}) for name in ('refuge', 'experience', 'renovation'))
    return (
        (Q(target=UploadTarget.AVATAR) & ~refuge & ~experience & ~renovation)
        | (Q(target=UploadTarget.REFUGE) & refuge & ~experience & ~renovation)
        | (Q(target=UploadTarget.EXPERIENCE) & refuge & experience & ~renovation)
        | (Q(target=UploadTarget.RENOVATION) & refuge & ~experience & renovation))


def _state_check():
    confirmed, failed = Q(status=UploadStatus.CONFIRMED), Q(status=UploadStatus.FAILED)
    return (
        ((confirmed & Q(result_key__isnull=False)) | (~confirmed & Q(result_key__isnull=True)))
        & ((failed & Q(failure_reason__isnull=False)) | (~failed & Q(failure_reason__isnull=True))))


class UploadIntent(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    user = models.ForeignKey(
        UserAccount, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='user_uid',
        related_name='+')
    target = models.CharField(max_length=10, choices=UploadTarget.choices)
    content_type = models.CharField(max_length=100)
    size = models.BigIntegerField()
    quarantine_key = models.TextField(unique=True)
    refuge = models.ForeignKey(
        Refuge, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='refuge_id', related_name='+')
    experience = models.ForeignKey(
        Experience, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='experience_id', related_name='+')
    renovation = models.ForeignKey(
        Renovation, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='renovation_id', related_name='+')
    status = models.CharField(max_length=9, choices=UploadStatus.choices, db_default=UploadStatus.PENDING)
    external_source_url = models.TextField(null=True, blank=True)
    taken_at = models.DateTimeField(null=True, blank=True)
    rights_confirmed_at = models.DateTimeField()
    created_at = models.DateTimeField(db_default=TransactionNow())
    expire_at = models.DateTimeField(db_default=TransactionNow() + RETENTION)
    result_key = models.TextField(null=True, blank=True)
    failure_reason = models.CharField(max_length=24, null=True, blank=True, choices=UploadFailureReason.choices)

    class Meta:
        db_table = 'moderation"."upload_intents'
        constraints = [
            models.CheckConstraint(condition=Q(target__in=UploadTarget.values), name='upload_intents_target_ck'),
            models.CheckConstraint(condition=Q(status__in=UploadStatus.values), name='upload_intents_status_ck'),
            models.CheckConstraint(
                condition=Q(failure_reason__isnull=True) | Q(failure_reason__in=UploadFailureReason.values),
                name='upload_intents_failure_reason_ck'),
            models.CheckConstraint(condition=Q(size__gt=0), name='upload_intents_size_ck'),
            models.CheckConstraint(condition=Q(external_source_url__isnull=True) | (
                Q(external_source_url__startswith='https://') & Q(LessThanOrEqual(Length('external_source_url'), 2048))),
                name='upload_intents_external_source_url_ck'),
            models.CheckConstraint(condition=_shape_check(), name='upload_intents_shape_ck'),
            models.CheckConstraint(condition=_state_check(), name='upload_intents_state_ck'),
            models.CheckConstraint(condition=Q(expire_at__gt=F('created_at')), name='upload_intents_expire_ck'),
        ]
        indexes = [
            models.Index(fields=['expire_at'], name='upload_intents_expire_idx'),
            models.Index(fields=['user', '-created_at'], name='upload_intents_user_idx'),
            models.Index(fields=['refuge'], name='upload_intents_refuge_idx', condition=Q(refuge__isnull=False)),
            models.Index(fields=['experience'], name='upload_intents_experience_idx',
                         condition=Q(experience__isnull=False)),
            models.Index(fields=['renovation'], name='upload_intents_renovation_idx',
                         condition=Q(renovation__isnull=False)),
        ]

    def __str__(self):
        return f'UploadIntent {self.pk}'
