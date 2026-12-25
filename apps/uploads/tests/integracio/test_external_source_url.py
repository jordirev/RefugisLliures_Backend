"""
`external_source_url`: la pàgina d'on ve una foto importada. Només la pot indicar un admin, només per a fotos de
refugi i només amb enllaços https a les webs de `SOURCE_HOSTS` (l'app els obre). Es copia al mitjà publicat i surt al `MediaItem`.
"""
import pytest
from django.test import TestCase

from apps.uploads.tests.helpers import (
    CONFIRM, INTENTS, admin_claims, api_get, api_post, file_spec, intent_body, make_jpeg_with_gps, sql,
    user_claims)

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]

SOURCE = 'https://www.pyrenees-refuges.com/cabane/cabane-d-en-dela-903'


def body(refuge, source=SOURCE, size=1000):
    return {**intent_body('refuge', refuge, files=[file_spec('image/jpeg', size)]), 'external_source_url': source}


def test_un_admin_publica_una_foto_amb_origen(client, world, r2store):
    data = make_jpeg_with_gps()
    resp = api_post(client, INTENTS, admin_claims('adm'), body(world[0], size=len(data)))
    assert resp.status_code == 201, resp.content
    upload_id = resp.json()['uploads'][0]['upload_id']
    r2store.put_quarantine(upload_id, data)
    with TestCase.captureOnCommitCallbacks(execute=True):
        item = api_post(client, CONFIRM, admin_claims('adm'), {'upload_ids': [upload_id]}).json()['uploaded'][0]
    assert item['external_source_url'] == SOURCE
    listed = api_get(client, f'/api/refuges/{world[0].pk}/media/', user_claims('u1')).json()['media']
    assert [m['external_source_url'] for m in listed if m['key'] == item['key']] == [SOURCE]


def test_un_usuari_normal_no_pot_indicar_l_origen(client, world, r2store):
    resp = api_post(client, INTENTS, user_claims('u1'), body(world[0]))
    assert resp.status_code == 403 and resp.json()['code'] == 'admin_required'
    assert sql('SELECT count(*) FROM moderation.upload_intents')[0][0] == 0


@pytest.mark.parametrize('source', [
    'http://www.pyrenees-refuges.com/cabane/x-1', 'https://example.com/x', 'javascript:alert(1)',
    'https://www.pyrenees-refuges.com.example.com/x', 'https://www.pyrenees-refuges.com@example.com/x'])
def test_origens_no_admesos(client, world, r2store, source):
    resp = api_post(client, INTENTS, admin_claims('adm'), body(world[0], source))
    assert resp.status_code == 400 and 'external_source_url' in resp.json()['details']


def test_l_origen_nomes_es_per_a_fotos_de_refugi(client, world, r2store):
    resp = api_post(client, INTENTS, admin_claims('adm'), {**intent_body('avatar'), 'external_source_url': SOURCE})
    assert resp.status_code == 400 and 'external_source_url' in resp.json()['details']
