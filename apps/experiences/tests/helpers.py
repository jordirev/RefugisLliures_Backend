import importlib
import uuid
from datetime import datetime, timezone as dt_timezone

from apps.accounts.tests.helpers import (  # noqa: F401  (re-exportats)
    MEDIA_ITEM_KEYS, QueryCounter, T0, VERIFY, admin_claims, api_delete, api_get, api_patch, api_post, as_owner, at,
    count_all, make_media, make_refuge, sql, user_claims)

from apps.accounts.tests.helpers import make_user as _make_user

EXPERIENCES = '/api/experiences/'
EXP_KEYS = {'id', 'refuge_id', 'creator_uid', 'modified_at', 'comment', 'condition', 'visited_on', 'images_metadata'}
NOT_OWNER = 'not_owner'
ZERO_UUID = '00000000-0000-0000-0000-000000000000'


def make_user(uid='u1', username='', **fields):
    fields.setdefault('age_confirmed_at', at())
    fields.setdefault('age_threshold', 16)
    return _make_user(uid, username, **fields)


def experience_models():
    return importlib.import_module('apps.experiences.models')


def exp_url(experience_id):
    return f'{EXPERIENCES}{experience_id}/'


def list_url(refuge_id):
    return f'{EXPERIENCES}?refuge_id={refuge_id}'


def new_body(refuge, comment='Refugi net i amb llenya.', condition=2):
    return {'refuge_id': str(getattr(refuge, 'pk', refuge)), 'comment': comment, 'condition': condition}


def make_experience(refuge, creator_uid, comment='Refugi net', condition=2, minutes=0, experience_id=None):
    rid = getattr(refuge, 'pk', refuge)
    cols = ['refuge_id', 'creator_uid', 'comment', 'condition', 'created_at', 'modified_at']
    params = [rid, creator_uid, comment, condition, at(minutes), at(minutes)]
    if experience_id is not None:
        cols.insert(0, 'id')
        params.insert(0, experience_id)
    rows = sql(f'INSERT INTO activity.experiences ({", ".join(cols)}) VALUES ({", ".join(["%s"] * len(cols))}) '
               'RETURNING id', params)
    return str(rows[0][0])


EXP_COLS = ('id', 'refuge_id', 'creator_uid', 'comment', 'created_at', 'modified_at', 'condition',
            'condition_counted_at')


def exp_row(experience_id):
    rows = sql(f'SELECT {", ".join(EXP_COLS)} FROM activity.experiences WHERE id = %s', [experience_id])
    if not rows:
        return None
    row = dict(zip(EXP_COLS, rows[0]))
    row['id'], row['refuge_id'] = str(row['id']), str(row['refuge_id'])
    return row


def exp_ids(refuge=None, creator_uid=None):
    where, params = [], []
    if refuge is not None:
        where.append('refuge_id = %s')
        params.append(getattr(refuge, 'pk', refuge))
    if creator_uid is not None:
        where.append('creator_uid = %s')
        params.append(creator_uid)
    clause = ('WHERE ' + ' AND '.join(where)) if where else ''
    return [str(r[0]) for r in sql(f'SELECT id FROM activity.experiences {clause} ORDER BY created_at, id', params)]


def refuge_state(refuge):
    rid = getattr(refuge, 'pk', refuge)
    return sql('SELECT condition, num_contributed_conditions, condition_reset_at FROM refuges.refuges WHERE id = %s',
               [rid])[0]


def set_refuge_state(refuge, condition, n, reset_at=None):
    rid = getattr(refuge, 'pk', refuge)
    with as_owner():
        sql('UPDATE refuges.refuges SET condition = %s, num_contributed_conditions = %s, condition_reset_at = %s '
            'WHERE id = %s', [condition, n, reset_at, rid])


def set_counted_at(experience_id, when):
    with as_owner():
        sql('UPDATE activity.experiences SET condition_counted_at = %s WHERE id = %s', [when, experience_id])


def make_exp_media(refuge, creator_uid, experience_id, key=None, status='visible', minutes=0, **fields):
    key = key or f'refugis-lliures/{refuge.pk}/{creator_uid}-exp-{minutes}-{status}.webp'
    return make_media(refuge, creator_uid, key=key, status=status, minutes=minutes, experience_id=experience_id,
                      **fields)


def media_keys_of(experience_id):
    rows = sql('SELECT key FROM refuges.refuge_media WHERE experience_id = %s ORDER BY uploaded_at, key',
               [experience_id])
    return [r[0] for r in rows]


def all_media_keys():
    return [r[0] for r in sql('SELECT key FROM refuges.refuge_media ORDER BY key')]


def is_uuid(value):
    try:
        return str(uuid.UUID(value)) == value
    except (ValueError, AttributeError, TypeError):
        return False


def utc(*args):
    return datetime(*args, tzinfo=dt_timezone.utc)


def deleted_keys(r2):
    keys = [c.args[0] for c in r2.delete_file.call_args_list]
    for c in r2.delete_files.call_args_list:
        keys += list(c.args[0])
    return keys


def fail_r2(r2):
    r2.delete_file.return_value = False
    r2.delete_files.side_effect = lambda keys: {'deleted': [], 'failed': list(keys)}
