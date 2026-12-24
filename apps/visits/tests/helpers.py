"""
Ajudes de test del domini visites (chunk 4).

Reutilitza les dels chunks 2 i 3 (`apps.accounts.tests.helpers`: `make_user`, `make_refuge`, `sql`, `QueryCounter`,
`api_get`/`api_post`/`api_patch`/`api_delete` sense crear el perfil de qui fa la peticio...). IMPORTANT: igual que a
`apps/accounts`, els tests han de crear l'usuari amb `make_user` abans de fer una peticio com a ell.

Les files de prova es creen amb SQL pla (rol `app` dins `system_context()`), perque els fixtures no depenguin del nom
dels models: nomes `test_models_constraints.py` els fa servir. Una visita s'hi identifica per `(refuge_id, visit_date)`:
no te taula ni `id` propis, existeix mentre hi ha algu apuntat.
"""
import importlib
import uuid
from datetime import date, timedelta

from apps.accounts.tests.helpers import (  # noqa: F401  (re-exportats)
    QueryCounter, admin_claims, api_delete, api_get, api_patch, api_post, as_owner, make_refuge, make_user, sql,
    user_claims)

_make_user = make_user


def make_user(uid='u1', username='', **fields):
    """Usuari amb perfil i edat confirmada per defecte (POST/PATCH exigeixen `IsAgeConfirmed`); es pot sobreescriure."""
    from apps.accounts.tests.helpers import at
    fields.setdefault('age_confirmed_at', at(0))
    fields.setdefault('age_threshold', 16)
    return _make_user(uid, username=username, **fields)


PROFILE_REQUIRED = 'profile_required'
VISIT_KEYS = {'date', 'refuge_id', 'total_visitors', 'is_visitor', 'num_visitors'}

PARTS = 'activity.visit_participants'
TOTALS = 'activity.refuge_visit_totals'


def visit_models():
    return importlib.import_module('apps.visits.models')


def visit_services():
    return importlib.import_module('apps.visits.services')


def visit_selectors():
    return importlib.import_module('apps.visits.selectors')


# ---------- Dates (sempre l'avui de Madrid, mai el de la BD ni el d'UTC) ----------

def today():
    from apps.core.timezone_utils import get_madrid_today
    return get_madrid_today()


def day(offset=0):
    """Data de negoci: l'avui de Madrid +/- `offset` dies."""
    return today() + timedelta(days=offset)


def months_ago(d, months):
    """`d` menys `months` mesos naturals (29/02 -> 28/02), com la purga de 12 mesos (§8.3)."""
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    y, m = y, m + 1
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


# ---------- Dades de prova (SQL pla, rol app + system_context) ----------

def make_visit(refuge, visit_date, participants):
    """Apunta `participants` (`{uid: num_visitors}`) a la visita; en retorna la clau `(refuge_id, visit_date)`."""
    visit = (getattr(refuge, 'pk', refuge), visit_date)
    for uid, num in participants.items():
        add_participant(visit, uid, num)
    return visit


def add_participant(visit, uid, num_visitors=1):
    sql(f'INSERT INTO {PARTS} (refuge_id, visit_date, user_uid, num_visitors) VALUES (%s, %s, %s, %s)',
        [*visit, uid, num_visitors])


def visit_rows(refuge=None):
    """Claus `(refuge_id, visit_date)` de les visites que existeixen, ordenades per `(visit_date, refuge_id)`."""
    where, params = ('WHERE refuge_id = %s', [getattr(refuge, 'pk', refuge)]) if refuge is not None else ('', [])
    return sql(f'SELECT DISTINCT refuge_id, visit_date FROM {PARTS} {where} ORDER BY visit_date, refuge_id', params)


def visit_dates(refuge=None):
    return [visit_date for _, visit_date in visit_rows(refuge)]


def participant_rows(visit=None):
    """`{uid: num_visitors}` (tots els participants o els d'una visita)."""
    where, params = ('WHERE refuge_id = %s AND visit_date = %s', visit) if visit is not None else ('', [])
    return dict(sql(f'SELECT user_uid, num_visitors FROM {PARTS} {where}', params))


def total_of(visit):
    """Total de la vista `refuge_visit_totals` (0 si no hi ha ningu apuntat)."""
    rows = sql(f'SELECT total_visitors FROM {TOTALS} WHERE refuge_id = %s AND visit_date = %s', visit)
    return rows[0][0] if rows else 0


def visited_ids(uid):
    return [r[0] for r in sql('SELECT refuge_id FROM users.user_visited_refuges WHERE user_uid = %s '
                              'ORDER BY created_at, refuge_id', [uid])]


# ---------- URLs ----------

def refuge_visits_url(refuge_id):
    return f'/api/refuges/{refuge_id}/visits/'


def visit_url(refuge_id, visit_date):
    return f'/api/refuges/{refuge_id}/visits/{visit_date}/'


def user_visits_url(uid):
    return f'/api/users/{uid}/visits/'


def unknown_id():
    return str(uuid.uuid4())
