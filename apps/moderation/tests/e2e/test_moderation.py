"""Denunciar un mitjà, ocultar-lo, resoldre la denúncia i avisar-ne l'autor."""
from datetime import datetime

import pytest
import requests

from apps.core.e2e.plugin import make_image
from apps.core.seeding import seed_id, seed_uid

UNKNOWN = '00000000-0000-7000-8000-000000000000'
REPORTS, ADMIN_REPORTS = '/media/reports/', '/admin/media-reports/'
HIGH = ('child_sexual_abuse', 'child_endangerment', 'sexual_nonconsensual', 'terrorism_extremism', 'my_image')
NORMAL = ('violence_gore', 'hate_speech', 'harassment_bullying', 'animal_cruelty', 'self_harm', 'illegal_goods',
          'privacy_personal_data', 'intellectual_property', 'misleading_irrelevant', 'other')
REPORT_FIELDS = {
    'id', 'refuge_id', 'media_key', 'reporter_uid', 'reason', 'details', 'media_creator_uid', 'status', 'priority',
    'created_at', 'resolved_at', 'resolved_by', 'action', 'statement', 'source', 'media'}
STATEMENT = 'Motivació de la decisió ✔'


@pytest.fixture(scope='module')
def refuge(make_refuge):
    return make_refuge()


@pytest.fixture(scope='module')
def reporter(make_user):
    return make_user()


@pytest.fixture(scope='module')
def publish(upload, refuge):
    """`publish(client, 3)` -> les claus de tres fotos noves seves al refugi."""
    def _publish(client, count=1):
        files = [make_image(size=(48, 32)) for _ in range(count)]
        response = upload(client, 'refuge', files, refuge_id=refuge)
        assert response.status_code == 200 and response.json()['failed'] == [], response.text
        return [item['key'] for item in response.json()['uploaded']]
    return _publish


@pytest.fixture(scope='module')
def photo(make_user, publish):
    """Foto que cap test no arriba a denunciar amb èxit."""
    return publish(make_user())[0]


def report(client, refuge, key, reason='fraud_scam_spam', **fields):
    return client.post(REPORTS, {'refuge_id': refuge, 'media_key': key, 'reason': reason, **fields})


def reported(client, refuge, key, reason='fraud_scam_spam', **fields):
    response = report(client, refuge, key, reason, **fields)
    assert response.status_code == 201, response.text
    return response.json()


def resolve(admin, report_id, action='dismiss', statement=STATEMENT):
    return admin.patch(f'{ADMIN_REPORTS}{report_id}/', {'action': action, 'statement': statement})


def resolved(admin, report_id, action):
    response = resolve(admin, report_id, action)
    assert response.status_code == 200, response.text
    assert set(response.json()) == {'report', 'resolved_report_ids', 'media_status', 'strikes', 'user_blocked'}
    return response.json()


def reports_of(admin, key, status='pending'):
    response = admin.get(ADMIN_REPORTS, params={'status': status})
    assert response.status_code == 200, response.text
    assert response.json()['count'] == len(response.json()['reports'])
    return [item for item in response.json()['reports'] if item['media_key'] == key]


def notices_of(client):
    response = client.get(f'/users/{client.uid}/moderation-notices/')
    assert response.status_code == 200, response.text
    return response.json()['notices']


def sees(client, refuge, key):
    return key in [item['key'] for item in client.get(f'/refuges/{refuge}/media/').json()['media']]


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded, admin):
    pending = {item['id']: item for item in admin.get(ADMIN_REPORTS).json()['reports']}
    pending = pending[str(seed_id('denuncia-pendent'))]
    key = f"refugis-lliures/{seed_id('llac')}/{seed_id('foto-oculta')}.webp"
    media = pending.pop('media')
    assert datetime.fromisoformat(pending.pop('created_at')).utcoffset()
    assert pending == {
        'id': str(seed_id('denuncia-pendent')), 'refuge_id': str(seed_id('llac')), 'media_key': key,
        'reporter_uid': seed_uid('biel'), 'reason': 'my_image', 'details': None, 'media_creator_uid': seed_uid('anna'),
        'status': 'pending', 'priority': 'high', 'resolved_at': None, 'resolved_by': None, 'action': None,
        'statement': None, 'source': 'user'}
    assert (media['key'], media['status'], media['creator_uid']) == (key, 'hidden_pending_review', seed_uid('anna'))

    done = {item['id']: item for item in admin.get(ADMIN_REPORTS, params={'status': 'resolved'}).json()['reports']}
    done = done[str(seed_id('denuncia-resolta'))]
    assert (done['status'], done['action'], done['statement'], done['resolved_by'], done['media']['status']) == (
        'resolved', 'remove', 'Publicitat', seed_uid('admin'), 'removed')

    notice = next(item for item in notices_of(seeded('anna')) if item['id'] == str(seed_id('avis-ocult')))
    assert datetime.fromisoformat(notice.pop('created_at')).utcoffset()
    assert 'art. 20 DSA' in notice.pop('redress')
    assert notice == {
        'id': str(seed_id('avis-ocult')), 'uid': seed_uid('anna'), 'type': 'content_hidden',
        'statement': 'Contingut ocult de prova', 'refuge_id': str(seed_id('llac')), 'media_key': key,
        'reason': 'my_image', 'action': 'auto_hide', 'report_id': str(seed_id('denuncia-pendent')), 'automated': True,
        'strikes': None, 'content_type': 'media', 'content_id': None}
    assert str(seed_id('avis-ocult')) not in [item['id'] for item in notices_of(seeded('biel'))]


def test_tres_denunciants_l_oculten_i_descartar_les_denuncies_el_restaura(make_user, publish, admin, refuge):
    author, viewer, *reporters = [make_user() for _ in range(6)]
    key, = publish(author)
    first = reported(reporters[0], refuge, key)
    assert datetime.fromisoformat(first.pop('created_at')).utcoffset()
    first_id = first.pop('id')
    assert first == {'refuge_id': refuge, 'media_key': key, 'reason': 'fraud_scam_spam', 'details': None,
                     'status': 'pending', 'priority': 'normal', 'media_hidden': False}
    response = report(reporters[0], refuge, key, 'my_image')                           # ni amb un altre motiu
    assert (response.status_code, response.json()['code']) == (409, 'already_reported')
    assert reported(reporters[1], refuge, key, 'misleading_irrelevant')['media_hidden'] is False
    assert sees(viewer, refuge, key) and notices_of(author) == []

    third = reported(reporters[2], refuge, key, 'other', details='  No és aquest refugi: «Coll ñ 🏔»  ')
    assert (third['media_hidden'], third['details']) == (True, 'No és aquest refugi: «Coll ñ 🏔»')
    assert [sees(client, refuge, key) for client in (viewer, reporters[0], author, admin)] == [False, False, True, True]
    images = viewer.get(f'/refuges/{refuge}/').json()['images_metadata']
    assert key not in [item['key'] for item in images]
    hidden, = notices_of(author)
    assert (hidden['type'], hidden['action'], hidden['media_key'], hidden['report_id'], hidden['automated']) == (
        'content_hidden', 'auto_hide', key, third['id'], True)

    pending = reports_of(admin, key)
    assert [item['reporter_uid'] for item in pending] == [client.uid for client in reporters[:3]]
    assert [set(item) for item in pending] == [REPORT_FIELDS] * 3
    assert {item['media']['status'] for item in pending} == {'hidden_pending_review'}

    result = resolved(admin, first_id, 'dismiss')
    assert set(result['resolved_report_ids']) == {item['id'] for item in pending}
    assert (result['media_status'], result['strikes'], result['user_blocked']) == ('visible', None, False)
    assert result['report'].items() >= {
        'id': first_id, 'status': 'resolved', 'action': 'dismiss', 'statement': STATEMENT, 'resolved_by': admin.uid,
        'reporter_uid': reporters[0].uid, 'media_creator_uid': author.uid, 'source': 'user'}.items()
    assert sees(viewer, refuge, key)
    assert [item['type'] for item in notices_of(author)] == ['content_restored', 'content_hidden']   # els nous primer
    assert reports_of(admin, key) == [] and len(reports_of(admin, key, 'resolved')) == 3

    for report_id in (first_id, third['id']):                                          # la decisió val per a totes
        response = resolve(admin, report_id, 'remove')
        assert (response.status_code, response.json()['code']) == (409, 'already_resolved')
    assert report(reporters[0], refuge, key).status_code == 409
    assert reported(reporters[3], refuge, key)['media_hidden'] is False                # les resoltes ja no compten


def test_cada_motiu_te_la_seva_prioritat(make_user, publish, reporter, admin, refuge):
    author, viewer = make_user(), make_user()
    photos = publish(author, 10)
    keys = {**dict(zip(HIGH, photos)), **dict(zip(NORMAL, photos[5:] * 2))}            # dos denunciants no l'oculten
    for position, (reason, key) in enumerate(keys.items()):
        created = reported(reporter if position < 10 else viewer, refuge, key, reason, details='Detalls')
        assert (created['priority'], created['media_hidden']) == (
            ('high', True) if reason in HIGH else ('normal', False)), reason
    visible = {item['key'] for item in viewer.get(f'/refuges/{refuge}/media/').json()['media']}
    assert visible & set(photos) == set(photos[5:])
    assert {item['media_key'] for item in notices_of(author)} == set(photos[:5])

    listed = admin.get(ADMIN_REPORTS).json()['reports']
    order = [(item['priority'], datetime.fromisoformat(item['created_at'])) for item in listed]
    assert order == sorted(order)                                                      # 'high' < 'normal'
    assert set(photos) <= {item['media_key'] for item in listed}

    # Un mitjà que ja és ocult es pot continuar denunciant, sense un segon avís.
    assert reported(viewer, refuge, keys['my_image'], 'my_image')['media_hidden'] is False
    assert len(notices_of(author)) == len(HIGH)


def test_retirar_sumar_infraccions_i_bloquejar_a_la_tercera(make_user, publish, reporter, admin, refuge):
    author, viewer = make_user(), make_user()
    keys = publish(author, 5)
    removed = resolved(admin, reported(reporter, refuge, keys[0], 'my_image')['id'], 'remove')
    assert (removed['media_status'], removed['strikes'], removed['user_blocked']) == ('removed', None, False)
    assert [sees(client, refuge, keys[0]) for client in (viewer, author, admin)] == [False, True, True]
    response = report(viewer, refuge, keys[0])
    assert (response.status_code, response.json()) == (404, {'error': 'Media not found'})
    assert [(item['type'], item['strikes'], item['automated']) for item in notices_of(author)] == [
        ('content_removed', None, False), ('content_hidden', None, True)]

    pending = reported(reporter, refuge, keys[4])['id']
    assert author.delete(f'/refuges/{refuge}/media/{keys[4]}/').status_code == 200     # l'autor l'esborra abans de res
    assert [item['media'] for item in reports_of(admin, keys[4])] == [None]
    result = resolved(admin, pending, 'remove_and_strike')                             # la infracció hi és igualment
    assert (result['media_status'], result['strikes'], result['user_blocked']) == (None, 1, False)

    for key, strikes in ((keys[1], 2), (keys[2], 3)):
        assert author.post('/media/upload-intents/confirm/', {'upload_ids': [UNKNOWN]}).status_code == 200
        result = resolved(admin, reported(reporter, refuge, key, 'violence_gore')['id'], 'remove_and_strike')
        assert (result['media_status'], result['strikes'], result['user_blocked']) == ('removed', strikes, strikes == 3)

    notices = notices_of(author)
    assert {(item['type'], item['strikes']) for item in notices[:2]} == {('account_blocked', 3), ('strike', 3)}
    assert [item['strikes'] for item in notices if item['type'] == 'strike'] == [3, 2, 1]
    assert next(item for item in notices if item['type'] == 'strike')['statement'] == STATEMENT
    for response in (author.post('/media/upload-intents/confirm/', {'upload_ids': [UNKNOWN]}),
                     report(author, refuge, keys[3])):
        assert (response.status_code, response.json()['code']) == (403, 'user_blocked')
    assert sees(viewer, refuge, keys[3])                                               # la resta segueix publicada


def test_abus_infantil_confirmat(make_user, publish, admin, refuge):
    """El mitjà es reté fora de l'abast de tothom, el compte es bloqueja i la denúncia sobreviu al denunciant."""
    author, first, second = make_user(), make_user(), make_user()
    key, ordinary = publish(author, 2)
    media = next(item for item in author.get(f'/refuges/{refuge}/media/').json()['media'] if item['key'] == key)
    by_first = reported(first, refuge, key)
    by_second = reported(second, refuge, key, 'child_sexual_abuse', details='Detalls del denunciant')
    reported(second, refuge, ordinary)

    result = resolved(admin, by_first['id'], 'remove')                                 # n'hi ha prou que ho digui una
    assert (result['media_status'], result['strikes'], result['user_blocked']) == ('held', None, True)
    assert set(result['resolved_report_ids']) == {by_first['id'], by_second['id']}
    assert not any(sees(client, refuge, key) for client in (author, admin, first))
    assert [requests.get(media[url], timeout=60).status_code for url in ('url', 'thumb_url')] == [404, 404]
    for held in (key, f'moderation-hold/{key}'):
        assert report(first, refuge, held).json() == {'error': 'Media not found'}
    assert {item['type'] for item in notices_of(author)} == {'content_hidden', 'content_removed', 'account_blocked'}
    response = report(author, refuge, ordinary)
    assert (response.status_code, response.json()['code']) == (403, 'user_blocked')

    assert second.delete(f'/users/{second.uid}/').status_code == 204
    kept = {item['id']: item for item in reports_of(admin, key, 'resolved')}
    anonymous_report = kept[by_second['id']]
    assert (anonymous_report['reporter_uid'], anonymous_report['details'], anonymous_report['media']) == (
        'unknown', 'Detalls del denunciant', None)
    assert kept[by_first['id']]['reporter_uid'] == first.uid
    assert reports_of(admin, ordinary) == []                                           # les altres cauen amb l'usuari


@pytest.mark.parametrize('fields, invalid', [
    ({'reason': 'perque_si'}, 'reason'), ({'reason': None}, 'reason'), ({'reason': 'other'}, 'details'),
    ({'reason': 'other', 'details': ' \n\t '}, 'details'), ({'details': 'x' * 1001}, 'details'),
    ({'details': ['x']}, 'details'), ({'details': 'a\x00b'}, 'details'),
    ({'refuge_id': None}, 'refuge_id'), ({'refuge_id': ''}, 'refuge_id'), ({'refuge_id': 'x' * 101}, 'refuge_id'),
    ({'media_key': None}, 'media_key'), ({'media_key': ''}, 'media_key'), ({'media_key': 'x' * 501}, 'media_key'),
    ({'media_key': {'key': 'x'}}, 'media_key'),
])
def test_denuncies_invalides(reporter, refuge, photo, fields, invalid):
    body = {'refuge_id': refuge, 'media_key': photo, 'reason': 'fraud_scam_spam', **fields}
    response = reporter.post(REPORTS, body)
    assert response.status_code == 400, response.text
    assert (response.json()['error'], set(response.json()['details'])) == ('Dades invàlides', {invalid})


def test_limit_dels_detalls_i_cos_que_no_es_un_objecte(make_user, publish, reporter, refuge):
    key, = publish(make_user())
    assert reported(reporter, refuge, key, 'other', details='ñ' * 1000, status='resolved')['status'] == 'pending'
    response = reporter.post(REPORTS, {})
    assert response.status_code == 400
    assert set(response.json()['details']) == {'refuge_id', 'media_key', 'reason'}
    assert reporter.post(REPORTS, ['x']).status_code == 400
    assert reporter.get(REPORTS).status_code == 405


def test_mitja_o_refugi_inexistents(reporter, refuge, photo):
    for unknown in (UNKNOWN, 'no-es-un-uuid'):
        response = report(reporter, unknown, photo)
        assert (response.status_code, response.json()) == (404, {'error': 'Refugi not found'})
    for wrong_refuge, key in ((refuge, f'refugis-lliures/{refuge}/{UNKNOWN}.webp'), (refuge, 'moderation-hold/x'),
                              (str(seed_id('cim')), photo)):                           # la foto és d'un altre refugi
        response = report(reporter, wrong_refuge, key)
        assert (response.status_code, response.json()) == (404, {'error': 'Media not found'})


def test_qui_no_pot_denunciar(seeded, login, anonymous, make_user, publish, refuge, photo):
    assert report(anonymous, refuge, photo).status_code == 401
    for client, code in ((seeded('sense-edat'), 'age_not_confirmed'), (seeded('bloquejat'), 'user_blocked'),
                         (login(seed_uid('e2e-sense-perfil')), 'profile_required')):
        response = report(client, refuge, photo)
        assert (response.status_code, response.json()['code']) == (403, code)
    author = make_user()
    response = report(author, refuge, publish(author)[0])
    assert (response.status_code, response.json()['code']) == (403, 'own_media')


def test_nomes_un_admin_llista_i_resol(anonymous, login, reporter, admin):
    pending = seed_id('denuncia-pendent')
    no_profile = login(seed_uid('e2e-admin-sense-perfil'), admin=True)
    for client, code in ((anonymous, 401), (reporter, 403), (no_profile, 403)):
        assert client.get(ADMIN_REPORTS).status_code == code
        assert resolve(client, pending).status_code == code
        assert resolve(client, pending, 'no-valida').status_code == code  # els permisos, abans que les dades
    assert no_profile.get(ADMIN_REPORTS).json()['code'] == 'profile_required'
    for status in ('oberta', 'PENDING'):
        response = admin.get(ADMIN_REPORTS, params={'status': status})
        assert response.status_code == 400
        assert set(response.json()['details']) == {'status'}
    assert admin.post(ADMIN_REPORTS, {}).status_code == 405
    assert admin.get(f'{ADMIN_REPORTS}{pending}/').status_code == 405


@pytest.mark.parametrize('body, invalid', [
    ({}, {'action', 'statement'}), ({'action': 'prohibir', 'statement': 'x'}, {'action'}),
    ({'action': None, 'statement': 'x'}, {'action'}), ({'action': 'dismiss'}, {'statement'}),
    ({'action': 'dismiss', 'statement': ' \n '}, {'statement'}),
    ({'action': 'dismiss', 'statement': None}, {'statement'}),
    ({'action': 'dismiss', 'statement': 'x' * 2001}, {'statement'}),
    ({'action': 'dismiss', 'statement': 'a\x00b'}, {'statement'}),
])
def test_resolucions_invalides(admin, body, invalid):
    response = admin.patch(f"{ADMIN_REPORTS}{seed_id('denuncia-pendent')}/", body)
    assert response.status_code == 400, response.text
    assert set(response.json()['details']) == invalid


def test_denuncia_inexistent_i_motivacio_al_limit(admin):
    for unknown in (UNKNOWN, 'no-es-un-uuid'):
        response = resolve(admin, unknown, statement='ñ' * 2000)
        assert (response.status_code, response.json()) == (404, {'error': 'Report not found'})


def test_els_avisos_son_nomes_per_a_l_afectat(seeded, login, anonymous, reporter, admin):
    path = f"/users/{seed_uid('anna')}/moderation-notices/"
    assert anonymous.get(path).status_code == 401
    assert [client.get(path).status_code for client in (reporter, admin)] == [403, 403]
    no_profile = login(seed_uid('e2e-sense-perfil'))
    response = no_profile.get(f'/users/{no_profile.uid}/moderation-notices/')
    assert (response.status_code, response.json()['code']) == (403, 'profile_required')
    assert notices_of(seeded('bloquejat')) == [] == notices_of(seeded('sense-edat'))   # qui és bloquejat els pot llegir
    assert seeded('anna').post(path, {}).status_code == 405


def test_la_purga_conserva_el_que_es_recent(make_user, publish, reporter, admin, refuge, manage):
    author = make_user()
    key, = publish(author)
    resolved(admin, reported(reporter, refuge, key)['id'], 'remove')
    result = manage('purge_moderation')
    assert result.returncode == 0, result.stderr
    assert 'Denúncies purgades: ' in result.stdout and 'Avisos purgats: ' in result.stdout
    assert len(reports_of(admin, key, 'resolved')) == len(notices_of(author)) == 1
