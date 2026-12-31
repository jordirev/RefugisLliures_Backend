import pytest
from django.db import DatabaseError, connection, transaction

from apps.accounts import services as accounts
from apps.core.rls import rls_context, system_context
from apps.refuges.models import RefugeMedia
from apps.renovations.tests.helpers import day, make_renovation, missing_uuid, reno_url
from apps.uploads.models import UploadIntent
from apps.uploads.tests.helpers import (
    CONFIRM, INTENTS, admin_claims, api_delete, api_get, api_post, file_spec, intent_body, make_png, make_user, sql,
    user_claims)
from django.test import TestCase

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]


@pytest.fixture
def ended(world):
    for uid in ('org', 'part', 'fora', 'expulsat'):
        make_user(uid)
    return make_renovation(world[0], 'org', ini=day(-5), fin=day(-1), participants=['part'], expelled=['expulsat'])


def ask(client, renovation, uid='part', refuge=None, claims=None, files=None):
    body = {**intent_body('renovation', refuge, files=files), 'renovation_id': str(renovation)}
    return api_post(client, INTENTS, claims or user_claims(uid), body)


def publish(client, r2store, renovation, uid='part'):
    data = make_png()
    response = ask(client, renovation, uid, files=[file_spec('image/png', len(data))])
    assert response.status_code == 201, response.content
    upload_id = response.json()['uploads'][0]['upload_id']
    r2store.put_quarantine(upload_id, data)
    with TestCase.captureOnCommitCallbacks(execute=True):
        confirmed = api_post(client, CONFIRM, user_claims(uid), {'upload_ids': [upload_id]})
    assert confirmed.status_code == 200, confirmed.content
    return confirmed.json()


def media_of(client, refuge, uid='fora'):
    response = api_get(client, f'/api/refuges/{refuge.pk}/media/', user_claims(uid))
    assert response.status_code == 200, response.content
    return response.json()['media']


@pytest.mark.parametrize('uid', ['org', 'part'])
def test_la_foto_queda_al_refugi_amb_qui_l_ha_feta_i_la_reforma(client, world, r2store, ended, uid):
    result = publish(client, r2store, ended, uid)
    assert result['failed'] == []
    item, = media_of(client, world[0])
    assert (item['key'], item['creator_uid'], item['renovation_id'], item['experience_id']) == (
        result['uploaded'][0]['key'], uid, str(ended), None)


def test_quan_ja_n_hi_ha_tots_dos_en_poden_penjar_mes_i_ningu_mes(client, world, r2store, ended):
    for uid in ('org', 'part', 'org', 'part'):
        assert publish(client, r2store, ended, uid)['failed'] == []
    assert sorted(item['creator_uid'] for item in media_of(client, world[0])) == ['org', 'org', 'part', 'part']
    assert ask(client, ended, 'fora').status_code == 403


def test_les_altres_fotos_no_tenen_reforma(client, world, r2store, ended):
    with system_context():
        RefugeMedia.objects.create(key='k/a.webp', refuge=world[0], creator_id='org', media_type='image',
                                   content_type='image/webp', rights_confirmed_at='2026-01-01T00:00Z')
    assert [item['renovation_id'] for item in media_of(client, world[0])] == [None]


@pytest.mark.parametrize('uid', ['fora', 'expulsat'])
def test_qui_no_hi_era_no_hi_pot_penjar_fotos(client, world, ended, uid):
    response = ask(client, ended, uid)
    assert response.status_code == 403 and response.json()['code'] == 'not_participant'


def test_abans_d_acabar_encara_no(client, world, ended):
    running = make_renovation(world[1], 'org', ini=day(-2), fin=day(0), participants=['part'])
    for uid in ('org', 'part'):
        response = ask(client, running, uid)
        assert response.status_code == 409 and response.json()['code'] == 'renovation_not_finished'
    assert api_post(client, reno_url(running, 'finish'), user_claims('org'), {}).status_code == 200
    assert ask(client, running).status_code == 201


def test_reforma_inexistent_refugi_equivocat_o_sense_reforma(client, world, ended):
    assert ask(client, missing_uuid()).status_code == 404
    assert ask(client, 'x').status_code == 404
    assert ask(client, ended, refuge=world[0]).status_code == 201
    assert ask(client, ended, refuge=world[1]).status_code == 400
    response = api_post(client, INTENTS, user_claims('part'), intent_body('renovation'))
    assert response.status_code == 400 and 'renovation_id' in response.json()['details']


def test_un_admin_pot_penjar_ne(client, world, ended):
    make_user('adm2')
    assert ask(client, ended, claims=admin_claims('adm2')).status_code == 201


def test_expulsat_o_desapuntat_entre_la_pujada_i_la_confirmacio(client, world, r2store, ended):
    data = make_png()
    upload_id = ask(client, ended, files=[file_spec('image/png', len(data))]).json()['uploads'][0]['upload_id']
    r2store.put_quarantine(upload_id, data)
    sql('DELETE FROM activity.renovation_participants WHERE renovation_id = %s', [ended])
    result = api_post(client, CONFIRM, user_claims('part'), {'upload_ids': [upload_id]}).json()
    assert result['uploaded'] == [] and result['failed'][0]['reason'] == 'processing_error'
    assert media_of(client, world[0]) == []
    assert not [key for key in r2store.keys() if key.startswith('refugis-lliures/')]


def test_si_s_esborra_la_reforma_la_foto_es_queda_al_refugi(client, world, r2store, ended):
    publish(client, r2store, ended)
    assert api_delete(client, reno_url(ended), user_claims('org')).status_code == 204
    item, = media_of(client, world[0])
    assert item['renovation_id'] is None and item['creator_uid'] == 'part'


def test_eliminar_el_compte_esborra_les_seves_fotos_i_no_les_dels_altres(client, world, r2store, ended):
    mine = publish(client, r2store, ended, 'org')['uploaded'][0]
    other = publish(client, r2store, ended, 'part')['uploaded'][0]
    with system_context():
        accounts._delete_user_data('org')
    assert [item['key'] for item in media_of(client, world[0])] == [other['key']]
    assert mine['key'] not in r2store.keys() and other['key'] in r2store.keys()
    assert media_of(client, world[0])[0]['renovation_id'] == str(ended)


@pytest.mark.parametrize('uid, allowed', [('part', True), ('org', True), ('fora', False), ('expulsat', False)])
def test_la_rls_nomes_deixa_lligar_una_foto_a_una_reforma_on_hi_eres(world, ended, uid, allowed):
    def insert(table, cols, values):
        with rls_context(uid), connection.cursor() as cur:
            cur.execute(f'INSERT INTO {table} ({cols}, refuge_id, renovation_id, rights_confirmed_at) '
                        f'VALUES ({", ".join(["%s"] * len(values))}, %s, %s, now())', [*values, world[0].pk, ended])
    inserts = [
        ('refuges.refuge_media', 'key, creator_uid, media_type, content_type', ['k/x.webp', uid, 'image', 'image/webp']),
        ('moderation.upload_intents', 'user_uid, target, content_type, size, quarantine_key',
         [uid, 'renovation', 'image/png', 5, 'quarantine/x'])]
    for args in inserts:
        if allowed:
            insert(*args)
        else:
            with pytest.raises(DatabaseError), transaction.atomic():
                insert(*args)


@pytest.mark.parametrize('fields', [
    {'target': 'renovation'}, {'target': 'refuge', 'renovation': True}, {'target': 'avatar', 'renovation': True}])
def test_la_forma_de_l_intent_la_comprova_la_bd(world, ended, fields):
    with pytest.raises(DatabaseError), transaction.atomic(), system_context():
        UploadIntent.objects.create(
            user_id='part', target=fields['target'], content_type='image/png', size=1, quarantine_key='q/1',
            refuge=None if fields['target'] == 'avatar' else world[0],
            renovation_id=ended if fields.get('renovation') else None, rights_confirmed_at='2026-01-01T00:00Z')
