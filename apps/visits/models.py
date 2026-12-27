from django.db import models
from django.db.models import Q

from apps.core.db_functions import TransactionNow


class VisitParticipant(models.Model):
    pk = models.CompositePrimaryKey('refuge', 'visit_date', 'user')
    refuge = models.ForeignKey(
        'refuges.Refuge', on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='refuge_id',
        related_name='+')
    visit_date = models.DateField()
    user = models.ForeignKey(
        'accounts.UserAccount', on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='user_uid', related_name='+')
    num_visitors = models.IntegerField()
    created_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = 'activity"."visit_participants'
        constraints = [
            models.CheckConstraint(condition=Q(num_visitors__gte=1), name='visit_participants_num_visitors_ck'),
        ]
        indexes = [
            models.Index(fields=['user'], include=['refuge', 'visit_date', 'num_visitors'],
                         name='visit_participants_user_idx'),
            models.Index(fields=['visit_date'], name='visit_participants_date_idx'),
        ]

    def __str__(self):
        return f'{self.user_id} @ {self.refuge_id} {self.visit_date}: {self.num_visitors}'


class VisitTotal(models.Model):
    pk = models.CompositePrimaryKey('refuge', 'visit_date')
    refuge = models.ForeignKey(
        'refuges.Refuge', on_delete=models.DO_NOTHING, db_constraint=False, db_column='refuge_id', related_name='+')
    visit_date = models.DateField()
    total_visitors = models.IntegerField()

    class Meta:
        managed = False
        db_table = 'activity"."refuge_visit_totals'
