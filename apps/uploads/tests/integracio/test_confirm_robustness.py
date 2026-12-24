"""
Confirmació de pujades quan alguna cosa falla a mig camí: R2 sense xarxa, petició que no arriba al COMMIT, coincidència
amb la llista de hashes dins d'un lot, error de SQL a la moderació, lot que no hi cap en el temps i dos avatars alhora.
"""
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from botocore.exceptions import EndpointConnectionError
from django.db import DatabaseError, connection
from django.test import TestCase

from apps.core.rls import rls_context
from apps.moderation.selectors import HashMatch
from apps.uploads.tests.helpers import (
    avatar_row, intent_row, make_avatar, make_intent, make_jpeg_with_gps, make_png, refuge_media_rows, sql)
from apps.uploads.tests.integracio.test_views_confirm import assert_failed, confirm, create_intent, published_keys

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]

BLOCK = HashMatch(entry_id='x', category='csam', match_type='sha256')
PASS = None


def new_png(client, r2store, world, size=(80, 60)):
    return create_intent(client, r2store, make_png(size), 'refuge', world[0], content_type='image/png')


def is_blocked():
    return sql("SELECT is_blocked FROM users.users WHERE uid = 'u1'")[0][0]


# ---------- R2 sense xarxa en netejar ----------

def test_error_de_xarxa_esborrant_quarantine_no_falla_ni_duplica_la_foto(client, world, r2store):
    network_error = EndpointConnectionError(endpoint_url='https://r2.test')
    r2store.client.delete_object.side_effect = r2store.client.delete_objects.side_effect = network_error
    upload_id = new_png(client, r2store, world)
    first = confirm(client, [upload_id])
    assert first.status_code == 200, first.content
    assert intent_row(upload_id)['status'] == 'confirmed'
    assert confirm(client, [upload_id]).json() == first.json() and len(refuge_media_rows()) == 1


# ---------- petició que no arriba al COMMIT ----------

def confirm_and_abort(services, upload_ids):
    """La petició mor (timeout del worker) després de processar els fitxers i abans del COMMIT."""
    with TestCase.captureOnCommitCallbacks(execute=True):
        with pytest.raises(TimeoutError):
            with rls_context(uid='u1'):
                services.confirm_upload_intents(uid='u1', upload_ids=upload_ids)
                raise TimeoutError


def test_una_confirmacio_avortada_es_pot_repetir(client, world, r2store, services):
    upload_id = new_png(client, r2store, world)
    confirm_and_abort(services, [upload_id])
    assert f'quarantine/{upload_id}' in r2store.store and intent_row(upload_id)['status'] == 'pending'
    assert len(confirm(client, [upload_id]).json()['uploaded']) == 1
    assert f'quarantine/{upload_id}' not in r2store.store


def test_una_confirmacio_avortada_no_perd_l_avatar_antic(client, world, r2store, services):
    make_avatar('u1', key='users-avatars/u1/old.webp')
    r2store.store['users-avatars/u1/old.webp'] = b'old'
    upload_id = create_intent(client, r2store, make_png(), 'avatar', content_type='image/png')
    confirm_and_abort(services, [upload_id])
    assert avatar_row('u1')['key'] == 'users-avatars/u1/old.webp' and 'users-avatars/u1/old.webp' in r2store.store


def test_un_bloqueig_avortat_es_torna_a_detectar(client, world, r2store, services, moderation):
    moderation.check.return_value = BLOCK
    upload_id = new_png(client, r2store, world)
    confirm_and_abort(services, [upload_id])
    assert is_blocked() is False and f'quarantine/{upload_id}' in r2store.store
    assert_failed(confirm(client, [upload_id]), upload_id, 'moderation_blocked')
    assert is_blocked() is True and r2store.keys('quarantine/') == []


# ---------- evidència ----------

def test_l_evidencia_son_els_bytes_que_han_coincidit(client, world, r2store, moderation):
    """La URL PUT encara és vàlida: el client pot substituir l'objecte de `quarantine/` mentre es processa."""
    upload_id = new_png(client, r2store, world)
    matched = r2store.store[f'quarantine/{upload_id}']

    def check(**_hashes):
        r2store.put_quarantine(upload_id, b'innocent')
        return BLOCK

    moderation.check.side_effect = check
    confirm(client, [upload_id])
    assert r2store.store == {f'moderation-hold/{upload_id}': matched}


def test_si_no_es_pot_desar_l_evidencia_l_original_es_conserva(client, world, r2store, moderation):
    moderation.check.return_value = BLOCK
    upload_id = new_png(client, r2store, world)
    r2store.fail_put_for = (upload_id,)
    assert_failed(confirm(client, [upload_id]), upload_id, 'moderation_blocked')
    assert is_blocked() is True and r2store.keys() == [f'quarantine/{upload_id}']


def test_si_no_es_pot_bloquejar_l_usuari_no_es_perd_res_i_es_torna_a_detectar(client, world, r2store, moderation):
    """La vista respon 500 però la transacció fa COMMIT: l'original no es pot haver programat per esborrar."""
    moderation.check.return_value = BLOCK
    upload_id = new_png(client, r2store, world)
    with patch('apps.uploads.services.account_services.set_blocked', side_effect=DatabaseError('x')):
        assert confirm(client, [upload_id]).status_code == 500
    assert f'quarantine/{upload_id}' in r2store.store and intent_row(upload_id)['status'] == 'pending'
    assert_failed(confirm(client, [upload_id]), upload_id, 'moderation_blocked')
    assert is_blocked() is True


# ---------- lot amb una coincidència ----------

def test_despres_d_una_coincidencia_no_es_publica_la_resta_del_lot(client, world, r2store, moderation):
    before, bad, after = [new_png(client, r2store, world, (80 + i, 60)) for i in range(3)]
    moderation.check.side_effect = [PASS, BLOCK, PASS]
    body = confirm(client, [before, bad, after]).json()
    assert len(body['uploaded']) == 1 and len(refuge_media_rows()) == 1
    assert body['failed'] == [{'upload_id': bad, 'reason': 'moderation_blocked'},
                              {'upload_id': after, 'reason': 'processing_error'}]
    assert intent_row(after)['status'] == 'pending' and moderation.check.call_count == 2


def test_un_bloqueig_antic_no_atura_el_lot_d_un_usuari_desbloquejat(client, world, r2store):
    old = make_intent('u1', 'refuge', refuge=world[0], status='failed', failure_reason='moderation_blocked')
    new = new_png(client, r2store, world)
    body = confirm(client, [old, new]).json()
    assert body['failed'] == [{'upload_id': old, 'reason': 'moderation_blocked'}] and len(body['uploaded']) == 1


# ---------- errors per fitxer ----------

def test_un_error_de_sql_a_la_moderacio_nomes_fa_fallar_aquell_fitxer(client, world, r2store, moderation):
    bad, good = new_png(client, r2store, world), new_png(client, r2store, world, (90, 60))

    def check(**_hashes):
        if moderation.check.call_count == 1:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1 / 0')                      # avorta la transacció de debò
        return PASS

    moderation.check.side_effect = check
    resp = confirm(client, [bad, good])
    assert resp.status_code == 200, resp.content
    assert resp.json()['failed'] == [{'upload_id': bad, 'reason': 'processing_error'}]
    assert len(resp.json()['uploaded']) == 1 and len(refuge_media_rows()) == 1
    assert (intent_row(bad)['status'], intent_row(good)['status']) == ('failed', 'confirmed')


def test_una_data_exif_impossible_no_impedeix_publicar(client, world, r2store):
    data = make_jpeg_with_gps((80, 60), orientation=1).replace(b'2024:07:15 10:20:30', b'2024:00:00 00:00:00')
    upload_id = create_intent(client, r2store, data, 'refuge', world[0])
    body = confirm(client, [upload_id]).json()
    assert body['failed'] == [] and body['uploaded'][0]['taken_at'] is None


# ---------- temps màxim d'una confirmació ----------

@pytest.fixture
def clock(monkeypatch, services):
    """Rellotge de la confirmació: `clock.now` només avança si el test ho diu."""
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(services, 'time', SimpleNamespace(monotonic=lambda: clock.now))
    return clock


def test_els_fitxers_que_no_hi_caben_queden_pendents_i_es_poden_tornar_a_confirmar(
        client, world, r2store, moderation, clock, services):
    ids = [new_png(client, r2store, world, (80 + i, 60)) for i in range(4)]

    def slow(**_hashes):
        clock.now += services.CONFIRM_START_SECONDS * 0.6           # el segon fitxer ja se'n passa
        return PASS

    moderation.check.side_effect = slow
    first = confirm(client, ids)
    assert first.status_code == 200, first.content
    assert first.json()['failed'] == [{'upload_id': pk, 'reason': 'retry_later'} for pk in ids[2:]]
    assert len(first.json()['uploaded']) == len(refuge_media_rows()) == 2
    assert [intent_row(pk)['status'] for pk in ids] == ['confirmed', 'confirmed', 'pending', 'pending']
    assert r2store.keys('quarantine/') == sorted(f'quarantine/{pk}' for pk in ids[2:])

    second = confirm(client, ids).json()                            # els ja confirmats no gasten temps
    assert second['failed'] == [] and len(second['uploaded']) == 4 and len(refuge_media_rows()) == 4


def test_una_baixada_lenta_no_comenca_el_processament(client, world, r2store, moderation, clock, services):
    upload_id = new_png(client, r2store, world)
    get_object = r2store.client.get_object.side_effect

    def slow(**kwargs):
        clock.now += services.CONFIRM_START_SECONDS + 1
        return get_object(**kwargs)

    r2store.client.get_object.side_effect = slow
    assert confirm(client, [upload_id]).json()['failed'] == [{'upload_id': upload_id, 'reason': 'retry_later'}]
    assert intent_row(upload_id)['status'] == 'pending' and not moderation.check.called


def test_sense_temps_un_intent_ja_resolt_respon_igual(client, world, r2store, clock, services, monkeypatch):
    done = new_png(client, r2store, world)
    confirm(client, [done])
    old = make_intent('u1', 'refuge', refuge=world[0], status='failed', failure_reason='too_large')
    monkeypatch.setattr(services, 'CONFIRM_START_SECONDS', -1)
    body = confirm(client, [done, old]).json()
    assert len(body['uploaded']) == 1 and body['failed'] == [{'upload_id': old, 'reason': 'too_large'}]


def test_un_fitxer_i_el_limit_d_inici_caben_als_30_s_de_gunicorn(services):
    from apps.uploads.media.image_processing_service import FFMPEG_TIMEOUT_SECONDS
    assert services.CONFIRM_START_SECONDS + FFMPEG_TIMEOUT_SECONDS <= 20


# ---------- dos avatars alhora ----------

def test_l_avatar_que_s_esborra_es_el_que_es_substitueix_de_debo(client, world, r2store):
    """Una altra petició canvia l'avatar mentre aquesta puja el seu: el fitxer d'aquella no pot quedar orfe."""
    make_avatar('u1', key='users-avatars/u1/a.webp')
    upload_id = create_intent(client, r2store, make_png(), 'avatar', content_type='image/png')
    put_object = r2store.client.put_object.side_effect

    def concurrent_avatar(**kwargs):
        sql("DELETE FROM users.user_avatars WHERE user_uid = 'u1'")
        make_avatar('u1', key='users-avatars/u1/b.webp')
        r2store.store['users-avatars/u1/b.webp'] = b'b'
        return put_object(**kwargs)

    r2store.client.put_object.side_effect = concurrent_avatar
    key = confirm(client, [upload_id]).json()['uploaded'][0]['key']
    assert avatar_row('u1')['key'] == key and published_keys(r2store) == [key]
