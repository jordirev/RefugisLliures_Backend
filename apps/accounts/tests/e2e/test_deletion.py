"""Esborrar el compte: què desapareix, què queda anònim i què en veuen els altres."""
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import requests

from apps.core.e2e.plugin import make_image
from apps.core.seeding import seed_uid
from apps.core.timezone_utils import get_madrid_today


def day(offset):
    return (get_madrid_today() + timedelta(days=offset)).isoformat()


def created(response):
    assert response.status_code in (200, 201), response.text
    return response.json()


def renovate(client, refuge, start):
    return created(client.post('/renovations/', {
        'refuge_id': refuge, 'ini_date': day(start), 'fin_date': day(start + 2), 'description': 'Teulada',
        'materials_needed': 'fusta', 'group_link': f'https://t.me/{secrets.token_hex(6)}'}))['id']


def photo(upload, client, target, **ids):
    uploaded, = created(upload(client, target, [make_image(size=(64, 48))], **ids))['uploaded']
    return uploaded


def assert_gone(client, tokens):
    """Ni compte de Firebase ni perfil, i amb el token que encara val no es pot tornar a crear."""
    path = f'/users/{client.uid}/'
    assert not tokens.exists(client.uid)
    response = client.get(path)
    assert (response.status_code, response.json()['code']) == (403, 'profile_required')
    response = client.post('/users/', {'username': 'Torno', 'birth_date': '1990-01-01'})
    assert (response.status_code, response.json()['code']) == (401, 'account_not_found')
    assert client.delete(path).status_code == 204                         # repetir-ho no és cap error


def test_esborrar_un_usuari_amb_contingut_a_tot_arreu(make_user, make_refuge, admin, anonymous, tokens, upload):
    leaver, other, refuge = make_user('Marxo'), make_user(), make_refuge()
    path, me = f'/users/{leaver.uid}/', {'refuge_id': refuge}

    created(leaver.post(f'{path}favorite-refuges/', me))
    created(leaver.post(f'{path}visited-refuges/', me))
    visit = f'/refuges/{refuge}/visits/{day(4)}/'
    created(other.post(visit, {'num_visitors': 1}))
    created(leaver.post(visit, {'num_visitors': 2}))
    alone = f'/refuges/{refuge}/visits/{day(5)}/'
    created(leaver.post(alone, {'num_visitors': 1}))
    own_renovation, joined = renovate(leaver, refuge, 10), renovate(other, refuge, 20)
    created(other.post(f'/renovations/{own_renovation}/participants/'))
    created(leaver.post(f'/renovations/{joined}/participants/'))
    own_doubt = created(leaver.post('/doubts/', {**me, 'message': 'Hi ha aigua?'}))['id']
    created(other.post(f'/doubts/{own_doubt}/answers/', {'message': 'Sí'}))
    doubt = created(other.post('/doubts/', {**me, 'message': 'Hi ha llenya?'}))['id']
    created(leaver.post(f'/doubts/{doubt}/answers/', {'message': 'No'}))
    experience = created(leaver.post('/experiences/', {**me, 'comment': 'Molt bé', 'condition': 2}))['experience']['id']
    condition = anonymous.get(f'/refuges/{refuge}/').json()['condition']
    proposal = created(leaver.post('/refuges-proposals/', {
        'action': 'update', **me, 'payload': {'places': 9}, 'comment': 'El meu telèfon és...'}))['id']
    photo(upload, leaver, 'avatar')
    photo(upload, leaver, 'refuge', refuge_id=refuge)
    photo(upload, leaver, 'experience', experience_id=experience)
    others_photo = photo(upload, other, 'refuge', refuge_id=refuge)['key']
    report = {**me, 'media_key': others_photo, 'reason': 'my_image'}
    assert created(leaver.post('/media/reports/', report))['media_hidden'] is True
    pending = created(leaver.post('/media/upload-intents/', {
        'target': 'avatar', 'rights_confirmed': True, 'files': [{'content_type': 'image/jpeg', 'size': 3}]}))
    assert requests.put(pending['uploads'][0]['put_url'], data=b'abc', headers=pending['uploads'][0]['headers'],
                        timeout=60).status_code == 200

    profile = leaver.get(path).json()
    assert (profile['num_shared_experiences'], profile['num_renovated_refuges']) == (1, 2)
    assert len(profile['uploaded_photos_keys']) == 2
    media = {item['key']: item for item in leaver.get(f'/refuges/{refuge}/media/').json()['media']}
    urls = [profile['avatar_metadata']['url'], *(media[key]['url'] for key in profile['uploaded_photos_keys'])]
    assert [requests.get(url, timeout=60).status_code for url in urls] == [200, 200, 200]

    assert anonymous.delete(path).status_code == 401
    assert other.delete(path).status_code == 403
    assert admin.delete(path).status_code == 403
    assert leaver.get(path).json()['username'] == 'Marxo'

    response = leaver.delete(path)
    assert (response.status_code, response.content) == (204, b'')
    assert_gone(leaver, tokens)

    assert other.get(path).status_code == 404
    assert admin.get(path).status_code == 404
    # On anava sol, la visita desapareix
    visits = other.get(f'/refuges/{refuge}/visits/').json()['result']
    assert [(item['date'], item['total_visitors']) for item in visits] == [(day(4), 1)]
    renovation, = other.get(f'/refuges/{refuge}/renovations/').json()
    assert (renovation['id'], renovation['participants_uids']) == (joined, [])
    assert other.get(f'/renovations/{own_renovation}/').status_code == 404
    assert other.get(f'/users/{other.uid}/').json()['num_renovated_refuges'] == 1
    remaining, = other.get('/doubts/', params=me).json()
    assert (remaining['id'], remaining['answers_count'], remaining['answers']) == (doubt, 0, [])
    assert other.get('/experiences/', params=me).json() == {'experiences': []}
    assert [requests.get(url, timeout=60).status_code for url in urls] == [404, 404, 404]

    detail = admin.get(f'/refuges/{refuge}/').json()
    assert detail['visitors'] == []
    assert detail['condition'] == condition                               # el vot es queda: no diu de qui és
    assert [item['key'] for item in detail['images_metadata']] == [others_photo]
    kept = next(item for item in admin.get('/refuges-proposals/', params={'refuge-id': refuge}).json()
                if item['id'] == proposal)
    assert (kept['creator_uid'], kept['comment'], kept['status'], kept['payload']) == (
        'unknown', None, 'pending', {'places': 9})

    # La foto que només ell havia denunciat continua oculta i algú se l'ha de mirar.
    assert make_user().get(f'/refuges/{refuge}/media/').json()['media'] == []
    pending_report, = [item for item in admin.get('/admin/media-reports/').json()['reports']
                       if item['media_key'] == others_photo]
    assert (pending_report['reporter_uid'], pending_report['source'], pending_report['details']) == (
        'system', 'automatic', 'reporter_account_deleted')


def test_esborrar_un_compte_sense_perfil(login, tokens):
    client = login(seed_uid(f'e2e-{secrets.token_hex(6)}'))
    assert client.delete(f'/users/{client.uid}/').status_code == 204
    assert_gone(client, tokens)


def test_dos_esborrats_alhora_van_be(user, tokens):
    tokens.token(user.uid)
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda _: user.delete(f'/users/{user.uid}/').status_code, range(2)))
    assert codes == [204, 204]
    assert_gone(user, tokens)


def test_un_bloquejat_es_pot_esborrar_pero_no_tornar_net(make_user, refuge, admin, tokens, upload):
    offender, reporter = make_user(), make_user()
    photos = created(upload(offender, 'refuge', [make_image(size=(64, 48)) for _ in range(3)],
                            refuge_id=refuge))['uploaded']
    for item in photos:                                                   # a la tercera infracció, bloquejat
        report = created(reporter.post('/media/reports/', {
            'refuge_id': refuge, 'media_key': item['key'], 'reason': 'fraud_scam_spam'}))['id']
        created(admin.patch(f'/admin/media-reports/{report}/', {'action': 'remove_and_strike', 'statement': 'Prova'}))
    response = offender.post('/doubts/', {'refuge_id': refuge, 'message': 'Hola'})
    assert (response.status_code, response.json()['code']) == (403, 'user_blocked')

    assert offender.get(f'/users/{offender.uid}/').status_code == 200
    assert offender.patch(f'/users/{offender.uid}/', {'username': 'Encara edito'}).status_code == 200
    assert offender.delete(f'/users/{offender.uid}/').status_code == 204
    assert_gone(offender, tokens)
    assert admin.get(f'/refuges/{refuge}/media/').json()['media'] == []
