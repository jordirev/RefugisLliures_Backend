import importlib
import uuid
from datetime import date, timedelta

from apps.accounts.tests.helpers import (  # noqa: F401  (re-exportats)
    QueryCounter, admin_claims, api_delete, api_get, api_patch, api_post, as_owner, make_refuge, make_user, sql,
    user_claims)

_make_user = make_user


def make_user(uid='u1', username='', **fields):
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


def today():
    from apps.core.timezone_utils import get_madrid_today
    return get_madrid_today()


def day(offset=0):
    return today() + timedelta(days=offset)


def months_ago(d, months):
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    y, m = y, m + 1
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


def make_visit(refuge, visit_date, participants):
    visit = (getattr(refuge, 'pk', refuge), visit_date)
    for uid, num in participants.items():
        add_participant(visit, uid, num)
    return visit


def add_participant(visit, uid, num_visitors=1):
    sql(f'INSERT INTO {PARTS} (refuge_id, visit_date, user_uid, num_visitors) VALUES (%s, %s, %s, %s)',
        [*visit, uid, num_visitors])


def visit_rows(refuge=None):
    where, params = ('WHERE refuge_id = %s', [getattr(refuge, 'pk', refuge)]) if refuge is not None else ('', [])
    return sql(f'SELECT DISTINCT refuge_id, visit_date FROM {PARTS} {where} ORDER BY visit_date, refuge_id', params)


def visit_dates(refuge=None):
    return [visit_date for _, visit_date in visit_rows(refuge)]


def participant_rows(visit=None):
    where, params = ('WHERE refuge_id = %s AND visit_date = %s', visit) if visit is not None else ('', [])
    return dict(sql(f'SELECT user_uid, num_visitors FROM {PARTS} {where}', params))


def total_of(visit):
    rows = sql(f'SELECT total_visitors FROM {TOTALS} WHERE refuge_id = %s AND visit_date = %s', visit)
    return rows[0][0] if rows else 0


def visited_ids(uid):
    return [r[0] for r in sql('SELECT refuge_id FROM users.user_visited_refuges WHERE user_uid = %s '
                              'ORDER BY created_at, refuge_id', [uid])]


def refuge_visits_url(refuge_id):
    return f'/api/refuges/{refuge_id}/visits/'


def visit_url(refuge_id, visit_date):
    return f'/api/refuges/{refuge_id}/visits/{visit_date}/'


def user_visits_url(uid):
    return f'/api/users/{uid}/visits/'


def unknown_id():
    return str(uuid.uuid4())
