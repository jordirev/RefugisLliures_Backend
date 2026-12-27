from django.db import models
from django.db.models import F, Q

from apps.accounts.models import UserAccount
from apps.core.db_functions import UUIDV7, TransactionNow, not_blank_max_length
from apps.refuges.models import Refuge

MESSAGE_MAX_LENGTH = 2000


class Doubt(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    refuge = models.ForeignKey(
        Refuge, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='refuge_id',
        related_name='+')
    creator = models.ForeignKey(
        UserAccount, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='creator_uid',
        related_name='+')
    message = models.TextField()
    created_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = 'activity"."doubts'
        constraints = [models.CheckConstraint(condition=not_blank_max_length('message', MESSAGE_MAX_LENGTH),
                                              name='doubts_message_ck')]
        indexes = [
            models.Index(fields=['refuge', '-created_at', '-id'], name='doubts_refuge_idx'),
            models.Index(fields=['creator'], name='doubts_creator_idx'),
        ]

    def __str__(self):
        return f'Doubt {self.pk}'


class Answer(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    doubt = models.ForeignKey(
        Doubt, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='doubt_id',
        related_name='answers')
    creator = models.ForeignKey(
        UserAccount, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='creator_uid',
        related_name='+')
    parent_answer = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='parent_answer_id', related_name='replies')
    message = models.TextField()
    created_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = 'activity"."answers'
        constraints = [
            models.CheckConstraint(condition=not_blank_max_length('message', MESSAGE_MAX_LENGTH),
                                   name='answers_message_ck'),
            models.CheckConstraint(condition=Q(parent_answer__isnull=True) | ~Q(parent_answer=F('id')),
                                   name='answers_not_self_parent_ck'),
            models.UniqueConstraint(fields=['doubt', 'id'], name='answers_doubt_id_uq'),
        ]
        indexes = [
            models.Index(fields=['doubt', 'created_at', 'id'], name='answers_doubt_created_idx'),
            models.Index(fields=['doubt', 'parent_answer'], name='answers_doubt_parent_idx'),
            models.Index(fields=['creator'], name='answers_creator_idx'),
        ]

    def __str__(self):
        return f'Answer {self.pk}'
