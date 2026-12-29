from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.db.models.lookups import LessThanOrEqual

from apps.accounts.models import UserAccount
from apps.core.db_functions import UUIDV7, TransactionNow, char_length
from apps.refuges.models import Refuge

COMMENT_MAX_LENGTH = 4000
REASON_MAX_LENGTH = 2000


class Action(models.TextChoices):
    CREATE = 'create'
    UPDATE = 'update'
    DELETE = 'delete'


class Status(models.TextChoices):
    TO_CHECK = 'to_check'
    PENDING = 'pending'
    APPROVED = 'approved'
    REJECTED = 'rejected'


def _max_length(field, limit):
    return Q(**{f'{field}__isnull': True}) | Q(LessThanOrEqual(char_length(field), limit))


class RefugeProposal(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    refuge = models.ForeignKey(
        Refuge, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='refuge_id', related_name='+')
    action = models.CharField(max_length=6, choices=Action.choices)
    status = models.CharField(max_length=8, choices=Status.choices, db_default=Status.PENDING)
    payload = models.JSONField(null=True, blank=True)
    refuge_snapshot = models.JSONField(null=True, blank=True)
    comment = models.TextField(null=True, blank=True)
    creator = models.ForeignKey(
        UserAccount, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='creator_uid', related_name='+')
    created_at = models.DateTimeField(db_default=TransactionNow())
    reviewer = models.ForeignKey(
        UserAccount, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='reviewer_uid', related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(null=True, blank=True)
    fields_to_check = ArrayField(models.TextField(), null=True, blank=True)

    class Meta:
        db_table = 'proposals"."refuge_proposals'
        constraints = [
            models.CheckConstraint(condition=Q(action__in=Action.values), name='refuge_proposals_action_ck'),
            models.CheckConstraint(condition=Q(status__in=Status.values), name='refuge_proposals_status_ck'),
            models.CheckConstraint(condition=_max_length('comment', COMMENT_MAX_LENGTH),
                                   name='refuge_proposals_comment_ck'),
            models.CheckConstraint(condition=_max_length('rejection_reason', REASON_MAX_LENGTH),
                                   name='refuge_proposals_reason_ck'),
        ]
        indexes = [
            models.Index(fields=['-created_at', '-id'], name='proposals_pending_idx',
                         condition=Q(status='pending')),
            models.Index(fields=['status', '-created_at', '-id'], name='proposals_status_idx'),
            models.Index(fields=['creator', '-created_at', '-id'], name='proposals_creator_idx'),
            models.Index(fields=['refuge', 'status'], name='proposals_refuge_idx'),
            models.Index(fields=['reviewer'], name='proposals_reviewer_idx', condition=Q(reviewer__isnull=False)),
        ]

    def __str__(self):
        return f'RefugeProposal {self.pk}'
