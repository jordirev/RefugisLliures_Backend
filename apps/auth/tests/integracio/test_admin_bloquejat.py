"""Un admin bloquejat per moderació conserva el claim `role == 'admin'`, però ja no pot actuar com a admin."""
import pytest

from apps.accounts.tests.helpers import (
    admin_claims, api_delete, api_get, api_patch, api_post, make_media, make_refuge, make_user, sql)

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.integration, pytest.mark.real_permissions]

ITEM = '00000000-0000-7000-8000-000000000000'
ADMIN_ROUTES = [
    (api_get, '/api/admin/media-reports/', ()), (api_patch, f'/api/admin/media-reports/{ITEM}/', ({},)),
    (api_get, '/api/refuges-proposals/', ()), (api_post, f'/api/refuges-proposals/{ITEM}/approve/', ({},)),
    (api_post, f'/api/refuges-proposals/{ITEM}/reject/', ({},)),
]


@pytest.fixture
def blocked_admin():
    make_user('adm')
    sql("UPDATE users.users SET is_blocked = true, blocked_reason = 'strikes', blocked_at = now() WHERE uid = 'adm'")
    return admin_claims('adm')


@pytest.mark.parametrize('call, path, body', ADMIN_ROUTES)
def test_les_rutes_d_admin_li_responen_user_blocked(client, blocked_admin, call, path, body):
    response = call(client, path, blocked_admin, *body)
    assert (response.status_code, response.json()['code']) == (403, 'user_blocked')


def test_un_admin_no_bloquejat_hi_entra(client):
    make_user('adm')
    assert api_get(client, '/api/admin/media-reports/', admin_claims('adm')).status_code == 200


def test_no_esborra_el_contingut_dels_altres(client, blocked_admin):
    make_user('autor')
    refuge = make_refuge()
    media = make_media(refuge, 'autor')
    assert api_delete(client, f'/api/refuges/{refuge.pk}/media/{media.key}/', blocked_admin).status_code == 403


def test_al_detall_d_un_refugi_no_veu_els_visitants(client, blocked_admin):
    refuge = make_refuge()
    assert 'visitors' not in api_get(client, f'/api/refuges/{refuge.pk}/', blocked_admin).json()
