import json

import pytest

from apps.accounts.tests.helpers import (
    FAV, PROFILE_REQUIRED, PUBLIC_KEYS, USERS, VIS, QueryCounter, add_list_row, admin_claims, api_get, make_avatar,
    make_media, make_refuge, make_user, sql, url, user_claims)
from apps.core import rate_limit

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]


def lookup(client, uids, claims=None, **extra):
    query = uids if isinstance(uids, str) else 'uids=' + ','.join(uids)
    return api_get(client, f'{USERS}?{query}', claims or user_claims('u1'), **extra)


@pytest.fixture
def people():
    make_user('u1', username='Anna', language_id='ca')
    make_user('u2', username='Bernat')
    make_user('u3')
    refuge = make_refuge()
    for uid in ('u1', 'u2'):
        add_list_row(FAV, uid, refuge)
        add_list_row(VIS, uid, refuge)
        make_media(refuge, uid, key=f'k/{uid}.webp')
    make_avatar('u1', key='users-avatars/u1/a.webp')
    make_avatar('u2', key='users-avatars/u2/a.webp', thumb_key='users-avatars/u2/t.webp', width=64, height=32,
                blurhash='LEHV')


def test_cada_element_es_igual_que_el_de_la_ruta_individual(client, people):
    results = lookup(client, ['u3', 'u2']).json()['results']
    singles = [api_get(client, url(uid), user_claims('u1')).content for uid in ('u3', 'u2')]
    assert [json.dumps(r, ensure_ascii=False, separators=(',', ':')).encode() for r in results] == singles


@pytest.mark.parametrize('claims', [user_claims('u1'), admin_claims('u1')])
def test_el_propi_uid_tambe_surt_amb_la_forma_publica(client, people, claims):
    response = lookup(client, ['u1', 'u2'], claims)
    assert [set(r) for r in response.json()['results']] == [PUBLIC_KEYS, PUBLIC_KEYS]
    own = api_get(client, url('u1'), user_claims('u2')).json()
    assert response.json()['results'][0] == own


def test_els_que_no_existeixen_s_ometen_i_es_conserva_l_ordre_demanat(client, people):
    response = lookup(client, ['u3', 'fantasma', 'u1', 'u2'])
    assert response.status_code == 200 and set(response.json()) == {'results'}
    assert [r['uid'] for r in response.json()['results']] == ['u3', 'u1', 'u2']
    assert lookup(client, ['fantasma']).json() == {'results': []}


@pytest.mark.parametrize('query', [
    '', 'uids=', 'uids=,', 'uids=u1,', 'uids=u1,,u2', 'uids=u1,u1', 'uids=u1&uids=u2', 'uids=u1,%20u2', 'uids=u1,%00',
    'uids=' + 'x' * 129, 'uids=' + ','.join(f'x{i}' for i in range(51))])
def test_parametre_invalid_400(client, people, query):
    response = lookup(client, query)
    assert response.status_code == 400, response.content
    assert response.json()['error'] == 'Dades invàlides' and set(response.json()['details']) == {'uids'}


def test_mateixos_permisos_que_la_ruta_individual(client, people):
    assert api_get(client, f'{USERS}?uids=u1').status_code == 401
    response = lookup(client, ['u1'], user_claims('ghost'))
    assert response.status_code == 403 and response.json()['error'] == PROFILE_REQUIRED
    sql("UPDATE users.users SET is_blocked = true WHERE uid = 'u3'")
    assert lookup(client, ['u2'], user_claims('u3')).status_code == \
        api_get(client, url('u2'), user_claims('u3')).status_code == 200


def test_el_nombre_de_consultes_no_depen_dels_uids(client, people):
    for i in range(50):
        make_user(f'x{i}')
        make_avatar(f'x{i}')
    counts = []
    for n in (1, 50):
        with QueryCounter() as queries:
            assert len(lookup(client, [f'x{i}' for i in range(n)]).json()['results']) == n
        counts.append(queries.count)
    assert counts == [2, 2]


def test_gasta_el_mateix_limit_que_les_peticions_una_a_una(client, people):
    uids = [f'x{i}' for i in range(50)]
    assert [lookup(client, uids).status_code for _ in range(7)] == [200] * 6 + [429]
    rate_limit.reset()
    assert lookup(client, [*uids, 'un-de-mes']).status_code == 400
