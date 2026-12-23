"""
Escriptures de `visits` i el job diari.

Excepcions de domini, cap tupla. Les funcions d'usuari s'executen dins el context de RLS de la petició (només es
poden tocar les files del propi `uid`; la comprovació és doble: filtre explícit + RLS). El job
(`process_yesterday_visits`, `purge_old_visits`) obre el seu propi `system_context()`.

Una visita `(refugi, data)` no té fila pròpia: existeix mentre algú hi és apuntat. Apuntar-se és un sol
`INSERT ... ON CONFLICT DO NOTHING` i sortir-ne un sol `DELETE`, de manera que no cal cap bloqueig entre usuaris.
"""
import logging
import re
import uuid
from datetime import date, timedelta
from typing import Optional

from django.db import connection

from apps.core.db_errors import fk_checked_now
from apps.core.ids import parse_uuid
from apps.core.timezone_utils import get_madrid_today
from apps.core.rls import system_context
from apps.refuges import selectors as refuge_selectors

from . import selectors
from .models import VisitParticipant
from .selectors import VisitSummary

logger = logging.getLogger(__name__)

RETENTION_MONTHS = 12            # §8.3, decisió 13: les visites de data concreta es purguen als 12 mesos
MAX_AHEAD_MONTHS = 12            # D36: una visita no pot ser a més de 12 mesos vista (si no, no es purgaria mai)
_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


class RefugeNotFound(Exception):
    """El refugi no existeix (inclou un ID que no és un UUID, com un ID antic de Firestore)."""


class VisitNotFound(Exception):
    """La visita (o el seu refugi) no existeix."""


class InvalidDateFormat(Exception):
    """La data de la URL no té el format `YYYY-MM-DD`."""


class VisitDateInPast(Exception):
    """La data de la visita és anterior a avui (Madrid)."""


class VisitDateTooFar(Exception):
    """La data de la visita és a més de `MAX_AHEAD_MONTHS` mesos d'avui (Madrid)."""


class AlreadyRegistered(Exception):
    """L'usuari ja és a la visita."""


class NotRegistered(Exception):
    """L'usuari no és a la visita."""


# ---------- Ajudes ----------

def parse_visit_date(value) -> date:
    """`date` d'un `date` o d'un text estricte `YYYY-MM-DD`; si no, `InvalidDateFormat`."""
    if isinstance(value, date):
        return value
    if isinstance(value, str) and _DATE_RE.match(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise InvalidDateFormat()


def _refuge_not_found(refuge_id) -> RefugeNotFound:
    return RefugeNotFound(f'Refugi amb ID {refuge_id} no trobat')


def _existing_refuge(refuge_id) -> uuid.UUID:
    pk = parse_uuid(refuge_id)
    if pk is None or not refuge_selectors.refuge_exists(pk):
        raise _refuge_not_found(refuge_id)
    return pk


def _visit_key(refuge_id, visit_date) -> tuple:
    """`(refuge_pk, date)` de la URL; `VisitNotFound` si l'ID o la data no són vàlids (no hi pot haver cap visita)."""
    pk = parse_uuid(refuge_id)
    try:
        d = parse_visit_date(visit_date)
    except InvalidDateFormat:
        raise VisitNotFound() from None
    if pk is None:
        raise VisitNotFound()
    return pk, d


def _no_own_row(pk, d) -> Exception:
    """Per què no s'ha tocat cap fila de l'usuari: no hi és apuntat o no hi ha cap visita."""
    return NotRegistered() if selectors.visit_exists(pk, d) else VisitNotFound()


def _months_before(d: date, months: int) -> date:
    """`d` menys `months` mesos naturals (el dia es retalla a l'últim del mes: 29/02 -> 28/02)."""
    year, month = divmod(d.year * 12 + d.month - 1 - months, 12)
    month += 1
    last_day = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(d.day, last_day))


# ---------- Lectures ----------

def get_refuge_visits(uid: str, refuge_id) -> list:
    pk = _existing_refuge(refuge_id)
    return selectors.list_refuge_visits(pk, uid)


def get_user_visits(uid: str) -> list:
    return selectors.list_user_visits(uid)


# ---------- Escriptures d'usuari ----------

def create_visit(uid: str, refuge_id, visit_date, num_visitors: int) -> VisitSummary:
    """
    Apunta `uid` a la visita `(refugi, data)`. `visit_date` és un `date` (o un text `YYYY-MM-DD`). Ordre de les
    comprovacions: refugi, format de data, data passada (avui és vàlid), data a més de 12 mesos vista (D36), ja
    registrat (0 files inserides). Si el refugi s'esborra entremig, també és un `RefugeNotFound`.
    """
    pk = _existing_refuge(refuge_id)
    d = parse_visit_date(visit_date)
    today = get_madrid_today()
    if d < today:
        raise VisitDateInPast()
    if d > _months_before(today, -MAX_AHEAD_MONTHS):
        raise VisitDateTooFar()
    with fk_checked_now({'activity.visit_participants_refuge_id_fk': lambda: _refuge_not_found(refuge_id),
                         'activity.visit_participants_user_uid_fk': None}):
        with connection.cursor() as cur:
            cur.execute(
                'INSERT INTO activity.visit_participants (refuge_id, visit_date, user_uid, num_visitors) '
                'VALUES (%s, %s, %s, %s) ON CONFLICT (refuge_id, visit_date, user_uid) DO NOTHING',
                [pk, d, uid, num_visitors])
            if cur.rowcount == 0:
                raise AlreadyRegistered()
    return selectors.get_visit(pk, d, uid)


def update_visit(uid: str, refuge_id, visit_date, num_visitors: int) -> VisitSummary:
    """Canvia el `num_visitors` de la fila de `uid`. No comprova la data (comportament de sempre)."""
    pk, d = _visit_key(refuge_id, visit_date)
    if not VisitParticipant.objects.filter(refuge_id=pk, visit_date=d, user_id=uid).update(num_visitors=num_visitors):
        raise _no_own_row(pk, d)
    return selectors.get_visit(pk, d, uid)


def remove_visitor(uid: str, refuge_id, visit_date) -> None:
    """Treu `uid` de la visita; si era l'últim, la visita deixa d'existir."""
    pk, d = _visit_key(refuge_id, visit_date)
    if not VisitParticipant.objects.filter(refuge_id=pk, visit_date=d, user_id=uid).delete()[0]:
        raise _no_own_row(pk, d)


# ---------- Job diari (sistema) ----------

def process_yesterday_visits(day: Optional[date] = None) -> dict:
    """
    Passa els participants de les visites de `day` (per defecte ahir, Madrid) a `user_visited_refuges`.

    Set-based: una `INSERT ... SELECT ... ON CONFLICT` (idempotent, conserva el `created_at` original i deixa a
    `visited_on` el dia més recent, com `accounts.services.add_visited`); el nombre de consultes no depèn del volum.
    No esborra cap visita (ho fa `purge_old_visits` als 12 mesos).
    `processed_visits` i `updated_refuges` = visites del dia; `total_visitors_added` = els seus participants.
    """
    day = day or get_madrid_today() - timedelta(days=1)      # sempre de Madrid, mai calculat al SQL (GOTCHAS #60)
    with system_context(), connection.cursor() as cur:
        cur.execute('SELECT count(DISTINCT refuge_id), count(*) FROM activity.visit_participants '
                    'WHERE visit_date = %s', [day])
        visits, participants = cur.fetchone()
        cur.execute(
            'INSERT INTO users.user_visited_refuges AS v (user_uid, refuge_id, visited_on) '
            'SELECT user_uid, refuge_id, visit_date FROM activity.visit_participants WHERE visit_date = %s '
            'ON CONFLICT (user_uid, refuge_id) DO UPDATE SET visited_on = greatest(v.visited_on, EXCLUDED.visited_on)',
            [day])
    return {'processed_visits': visits, 'updated_refuges': visits, 'total_visitors_added': participants}


def purge_old_visits() -> int:
    """Esborra les visites amb data anterior a avui menys 12 mesos. Retorna quantes visites (no participants)."""
    limit = _months_before(get_madrid_today(), RETENTION_MONTHS)
    with system_context():
        old = VisitParticipant.objects.filter(visit_date__lt=limit)
        visits = old.values('refuge_id', 'visit_date').distinct().count()
        old.delete()
    return visits
