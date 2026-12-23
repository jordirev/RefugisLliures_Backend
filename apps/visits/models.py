"""
Models de `visits` (schema `activity`; docs/design/postgres-schema.md §2.10, §4.1, §6.3).

Una visita és un `(refugi, dia)` amb algú apuntat: no té taula pròpia, existeix mentre té files a `VisitParticipant`
(privades per RLS). El total de visitants **no es desa**: surt de la vista `refuge_visit_totals` (`VisitTotal`), que
s'executa com a propietari i per tant suma totes les files encara que la RLS només deixi veure la de l'usuari (mai un
`Sum` directe).

Les FK són `DO_NOTHING` + `db_constraint=False`: la restricció real (`ON DELETE CASCADE`), la RLS, els grants i la
vista són a la migració per `RunSQL` (§6.3).
"""
from django.db import models
from django.db.models import Q

from apps.core.db_functions import TransactionNow


class VisitParticipant(models.Model):
    """`activity.visit_participants`: una fila per refugi, dia i usuari; privada (només la pròpia)."""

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
            # `GET /users/{uid}/visits/` i l'esborrat d'usuari (B5): sense recórrer la taula.
            models.Index(fields=['user'], include=['refuge', 'visit_date', 'num_visitors'],
                         name='visit_participants_user_idx'),
            models.Index(fields=['visit_date'], name='visit_participants_date_idx'),     # job diari (ahir, purga)
        ]

    def __str__(self):
        return f'{self.user_id} @ {self.refuge_id} {self.visit_date}: {self.num_visitors}'


class VisitTotal(models.Model):
    """Vista `activity.refuge_visit_totals` (només lectura): una fila per visita amb el total de visitants."""

    pk = models.CompositePrimaryKey('refuge', 'visit_date')
    refuge = models.ForeignKey(
        'refuges.Refuge', on_delete=models.DO_NOTHING, db_constraint=False, db_column='refuge_id', related_name='+')
    visit_date = models.DateField()
    total_visitors = models.IntegerField()

    class Meta:
        managed = False
        db_table = 'activity"."refuge_visit_totals'
