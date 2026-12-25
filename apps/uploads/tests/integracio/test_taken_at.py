"""
`files[].taken_at`: quan es va fer la foto, segons l'app (que perd l'EXIF en recodificar-la). Es copia al mitjà publicat si
el fitxer no porta la data; una data que no val s'ignora i no fa rebutjar la foto.
"""
from datetime import datetime, timedelta, timezone

import pytest
from django.test import TestCase

from apps.uploads.tests.helpers import (
    CONFIRM, INTENTS, api_post, file_spec, intent_body, make_jpeg_with_gps, make_png, sql, user_claims)

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]

TAKEN = '2023-02-01T18:03:11+01:00'


def create(client, target, refuge, taken_at, content_type='image/png', size=1000):
    spec = {**file_spec(content_type, size), 'taken_at': taken_at}
    resp = api_post(client, INTENTS, user_claims('u1'), intent_body(target, refuge, files=[spec]))
    assert resp.status_code == 201, resp.content
    return resp.json()['uploads'][0]['upload_id']


def stored():
    return sql('SELECT taken_at FROM moderation.upload_intents')[0][0]


def publish(client, r2store, refuge, data, taken_at, content_type='image/png'):
    upload_id = create(client, 'refuge', refuge, taken_at, content_type, len(data))
    r2store.put_quarantine(upload_id, data)
    with TestCase.captureOnCommitCallbacks(execute=True):
        body = api_post(client, CONFIRM, user_claims('u1'), {'upload_ids': [upload_id]}).json()
    assert body['failed'] == []
    return body['uploaded'][0]


def test_sense_exif_es_publica_la_data_de_l_app(client, world, r2store):
    assert publish(client, r2store, world[0], make_png(), TAKEN)['taken_at'] == TAKEN


def test_amb_exif_mana_l_exif(client, world, r2store):
    item = publish(client, r2store, world[0], make_jpeg_with_gps((300, 200)), TAKEN, 'image/jpeg')
    assert item['taken_at'] == '2024-07-15T10:20:30+02:00'


def test_sense_desplacament_es_hora_de_madrid(client, world, r2store):
    create(client, 'refuge', world[0], '2024-07-14T18:03:11')
    assert stored() == datetime(2024, 7, 14, 16, 3, 11, tzinfo=timezone.utc)


@pytest.mark.parametrize('value', [
    None, '', 'ahir', '2025-02-30T10:00:00', '2024-07-14T18:03:11+99:00', '0001-01-01T00:00:00+02:00', 1720000000, ['x'],
    (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()])
def test_una_data_que_no_val_s_ignora(client, world, r2store, value):
    create(client, 'refuge', world[0], value)
    assert stored() is None


def test_l_avatar_no_desa_la_data(client, world, r2store):
    create(client, 'avatar', None, TAKEN)
    assert stored() is None
