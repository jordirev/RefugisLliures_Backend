import importlib
import uuid
from datetime import datetime, timezone as dt_timezone

from apps.accounts.tests.helpers import (  # noqa: F401  (re-exportats)
    QueryCounter, T0, VERIFY, admin_claims, api_delete, api_get, api_post, as_owner, at, make_refuge, make_user, sql,
    user_claims)

from apps.accounts.tests.helpers import make_user as _make_user

DOUBTS = '/api/doubts/'
DOUBT_BASE_KEYS = {'id', 'refuge_id', 'creator_uid', 'message', 'created_at', 'answers_count'}
ANSWER_KEYS = {'id', 'creator_uid', 'message', 'created_at', 'parent_answer_id'}
NOT_OWNER = 'not_owner'


def make_user(uid='u1', username='', **fields):
    fields.setdefault('age_confirmed_at', at())
    fields.setdefault('age_threshold', 16)
    return _make_user(uid, username, **fields)


def doubt_models():
    return importlib.import_module('apps.doubts.models')


def doubt_url(doubt_id):
    return f'{DOUBTS}{doubt_id}/'


def answers_url(doubt_id):
    return f'{DOUBTS}{doubt_id}/answers/'


def answer_url(doubt_id, answer_id):
    return f'{DOUBTS}{doubt_id}/answers/{answer_id}/'


def list_url(refuge_id):
    return f'{DOUBTS}?refuge_id={refuge_id}'


def make_doubt(refuge, creator_uid, message='Hi ha aigua?', minutes=0):
    rid = getattr(refuge, 'pk', refuge)
    rows = sql('INSERT INTO activity.doubts (refuge_id, creator_uid, message, created_at) VALUES (%s, %s, %s, %s) '
               'RETURNING id', [rid, creator_uid, message, at(minutes)])
    return str(rows[0][0])


def make_answer(doubt_id, creator_uid, message='Sí, hi ha una font', parent=None, minutes=0, answer_id=None):
    if answer_id is None:
        rows = sql('INSERT INTO activity.answers (doubt_id, creator_uid, parent_answer_id, message, created_at) '
                   'VALUES (%s, %s, %s, %s, %s) RETURNING id', [doubt_id, creator_uid, parent, message, at(minutes)])
    else:
        rows = sql('INSERT INTO activity.answers (id, doubt_id, creator_uid, parent_answer_id, message, created_at) '
                   'VALUES (%s, %s, %s, %s, %s, %s) RETURNING id',
                   [answer_id, doubt_id, creator_uid, parent, message, at(minutes)])
    return str(rows[0][0])


def doubt_rows(refuge=None):
    where, params = ('WHERE refuge_id = %s', [getattr(refuge, 'pk', refuge)]) if refuge is not None else ('', [])
    rows = sql(f'SELECT id, refuge_id, creator_uid, message, created_at FROM activity.doubts {where} '
               'ORDER BY created_at, id', params)
    return [(str(r[0]), str(r[1]), r[2], r[3], r[4]) for r in rows]


def answer_rows(doubt_id=None):
    where, params = ('WHERE doubt_id = %s', [doubt_id]) if doubt_id is not None else ('', [])
    rows = sql('SELECT id, doubt_id, creator_uid, parent_answer_id, message, created_at '
               f'FROM activity.answers {where} ORDER BY created_at, id', params)
    return [(str(r[0]), str(r[1]), r[2], str(r[3]) if r[3] else None, r[4], r[5]) for r in rows]


def doubt_ids(refuge=None):
    return [r[0] for r in doubt_rows(refuge)]


def answer_ids(doubt_id=None):
    return [r[0] for r in answer_rows(doubt_id)]


def answers_of(doubt_json):
    return doubt_json['answers']


def is_uuid(value):
    try:
        return str(uuid.UUID(value)) == value
    except (ValueError, AttributeError, TypeError):
        return False


def utc(*args):
    return datetime(*args, tzinfo=dt_timezone.utc)


def build_tree(refuge, doubt_creator='u1'):
    d = make_doubt(refuge, doubt_creator, minutes=0)
    a = {}
    a['a1'] = make_answer(d, 'u2', 'a1', minutes=1)
    a['a1r'] = make_answer(d, 'u3', 'a1r', parent=a['a1'], minutes=2)
    a['a1rr'] = make_answer(d, 'u1', 'a1rr', parent=a['a1r'], minutes=3)
    a['a1s'] = make_answer(d, 'u2', 'a1s', parent=a['a1'], minutes=4)
    a['a2'] = make_answer(d, 'u3', 'a2', minutes=5)
    return d, a
