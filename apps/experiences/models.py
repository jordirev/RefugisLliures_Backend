from django.db import models
from django.db.models import Q

from apps.accounts.models import UserAccount
from apps.core.db_functions import UUIDV7, TransactionNow, not_blank_max_length
from apps.refuges.models import Refuge

COMMENT_MAX_LENGTH = 2000
CONDITION_MIN, CONDITION_MAX = 0, 3


class Experience(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    refuge = models.ForeignKey(
        Refuge, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='refuge_id',
        related_name='+')
    creator = models.ForeignKey(
        UserAccount, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='creator_uid',
        related_name='+')
    comment = models.TextField()
    created_at = models.DateTimeField(db_default=TransactionNow())
    modified_at = models.DateTimeField(db_default=TransactionNow())
    condition = models.SmallIntegerField()
    visited_on = models.DateField(null=True, blank=True)
    condition_counted_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = 'activity"."experiences'
        constraints = [
            models.CheckConstraint(condition=not_blank_max_length('comment', COMMENT_MAX_LENGTH),
                                   name='experiences_comment_ck'),
            models.CheckConstraint(condition=Q(condition__gte=CONDITION_MIN, condition__lte=CONDITION_MAX),
                                   name='experiences_condition_ck'),
        ]
        indexes = [
            models.Index(fields=['refuge', '-modified_at', '-id'], name='experiences_refuge_idx'),
            models.Index(fields=['creator', '-modified_at'], name='experiences_creator_idx'),
        ]

    def __str__(self):
        return f'Experience {self.pk}'
