"""
Lectures de `visits`: una consulta per cas d'ús, sense cache.

El total de cada visita surt de la vista `refuge_visit_totals` (`VisitTotal`), mai d'un `Sum` sobre els participants:
la RLS només deixa veure la fila de l'usuari i el total quedaria mutilat. `is_visitor`/`num_visitors` són sempre els de
l'usuari que pregunta; els participants d'altres mai surten d'aquí.
"""
import uuid
from dataclasses import dataclass
from datetime import date

from django.db.models import OuterRef, Subquery
from django.db.models.functions import Coalesce

from apps.core.timezone_utils import get_madrid_today

from .models import VisitParticipant, VisitTotal


@dataclass(frozen=True, slots=True)
class VisitSummary:
    """Visita tal com la veu `uid`: total de tothom i la seva pròpia participació (0 si no hi és)."""

    date: date
    refuge_id: uuid.UUID
    total_visitors: int
    num_visitors: int

    @property
    def is_visitor(self) -> bool:
        return self.num_visitors > 0


_SAME_VISIT = {'refuge_id': OuterRef('refuge_id'), 'visit_date': OuterRef('visit_date')}


def _refuge_visits(refuge_id: uuid.UUID, uid: str, **dates) -> list:
    """Visites d'un refugi amb el filtre de dates `dates`, per data ascendent."""
    mine = VisitParticipant.objects.filter(**_SAME_VISIT, user_id=uid)
    rows = (VisitTotal.objects.filter(refuge_id=refuge_id, **dates)
            .annotate(mine=Coalesce(Subquery(mine.values('num_visitors')), 0))
            .order_by('visit_date')
            .values_list('visit_date', 'refuge_id', 'total_visitors', 'mine'))
    return [VisitSummary(*row) for row in rows]


def list_refuge_visits(refuge_id: uuid.UUID, uid: str) -> list:
    """Visites d'avui (Madrid) en endavant d'un refugi."""
    return _refuge_visits(refuge_id, uid, visit_date__gte=get_madrid_today())


def get_visit(refuge_id: uuid.UUID, visit_date: date, uid: str) -> VisitSummary:
    """La visita on `uid` s'acaba d'apuntar o ha canviat la seva fila (per tant, existeix)."""
    return _refuge_visits(refuge_id, uid, visit_date=visit_date)[0]


def list_user_visits(uid: str) -> list:
    """
    Totes les visites on participa `uid` (passades i futures), per `(data DESC, refugi)`.

    El total és una subconsulta correlacionada: un `JOIN` amb la vista faria que Postgres agregués **tota** la taula de
    participants per llegir-ne dues desenes de files; així hi empeny `(refuge_id, visit_date)` i usa l'índex de la PK.
    """
    total = VisitTotal.objects.filter(**_SAME_VISIT).values('total_visitors')
    rows = (VisitParticipant.objects.filter(user_id=uid)
            .annotate(total=Subquery(total))
            .order_by('-visit_date', 'refuge_id')
            .values_list('visit_date', 'refuge_id', 'total', 'num_visitors'))
    return [VisitSummary(*row) for row in rows]


def visit_exists(refuge_id: uuid.UUID, visit_date: date) -> bool:
    """Hi ha algú apuntat a `(refugi, data)`?"""
    return VisitTotal.objects.filter(refuge_id=refuge_id, visit_date=visit_date).exists()
