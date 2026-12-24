"""Denunciar el text d'una experiència, un dubte o una resposta, resoldre la denúncia i avisar-ne l'autor."""
import pytest

from apps.core.seeding import seed_id, seed_name, seed_uid

UNKNOWN = '00000000-0000-7000-8000-000000000000'
REPORTS, ADMIN_REPORTS = '/text-reports/', '/admin/text-reports/'
STATEMENT = 'Motivació de la decisió ✔'


@pytest.fixture(scope='module')
def refuge(make_refuge):
    return make_refuge()


@pytest.fixture(scope='module')
def reporter(make_user):
    return make_user()


def publish(client, refuge, kind, text='Text de prova'):
    """Crea el text i en retorna l'ID."""
    if kind == 'experience':
        response = client.post('/experiences/', {'refuge_id': refuge, 'comment': text, 'condition': 2})
        assert response.status_code == 201, response.text
        return response.json()['experience']['id']
    response = client.post('/doubts/', {'refuge_id': refuge, 'message': text})
    assert response.status_code == 201, response.text
    if kind == 'answer':
        response = client.post(f"/doubts/{response.json()['id']}/answers/", {'message': text})
        assert response.status_code == 201, response.text
    return response.json()['id']


def report(client, kind, content_id, reason='hate_speech', **fields):
    return client.post(REPORTS, {'content_type': kind, 'content_id': content_id, 'reason': reason, **fields})


def reported(client, *args, **fields):
    response = report(client, *args, **fields)
    assert response.status_code == 201, response.text
    return response.json()['id']


def resolve(admin, report_id, action, statement=STATEMENT):
    return admin.patch(f'{ADMIN_REPORTS}{report_id}/', {'action': action, 'statement': statement})


def queue(admin, status='pending'):
    response = admin.get(ADMIN_REPORTS, params={'status': status})
    assert response.status_code == 200, response.text
    return {item['id']: item for item in response.json()['reports']}


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded, admin):
    item = queue(admin)[str(seed_id('denuncia-text'))]
    assert (item['content_type'], item['content_id']) == ('experience', str(seed_id('experiencia-biel')))
    assert item['text'] == item['current_text'] == 'Experiència de prova de biel'
    assert (item['refuge_id'], item['refuge_name']) == (str(seed_id('llac')), seed_name('llac'))
    assert (item['reporter_uid'], item['content_creator_uid']) == (seed_uid('anna'), seed_uid('biel'))
    assert seeded('anna').get(ADMIN_REPORTS).status_code == 403


@pytest.mark.parametrize('kind', ['experience', 'doubt', 'answer'])
def test_cicle_complet(make_user, admin, reporter, refuge, kind):
    author = make_user()
    text = publish(author, refuge, kind, 'Text a retirar')
    response = report(author, kind, text)
    assert (response.status_code, response.json()['code']) == (403, 'own_content')
    first = reported(reporter, kind, text, 'other', details='Motiu')
    response = report(reporter, kind, text)
    assert (response.status_code, response.json()['code']) == (409, 'already_reported')
    assert (queue(admin)[first]['text'], queue(admin)[first]['details']) == ('Text a retirar', 'Motiu')

    response = resolve(admin, first, 'remove_and_strike')
    assert response.status_code == 200, response.text
    assert (response.json()['content_removed'], response.json()['strikes']) == (True, 1)
    assert first not in queue(admin) and queue(admin, 'resolved')[first]['current_text'] is None
    assert resolve(admin, first, 'dismiss').status_code == 409
    assert report(reporter, kind, text).json()['code'] == 'not_found'
    notice, = author.get(f'/users/{author.uid}/moderation-notices/').json()['notices']
    assert (notice['type'], notice['content_type'], notice['content_id'], notice['statement']) == (
        'strike', kind, text, STATEMENT)


def test_descartar_deixa_el_text_com_estava(make_user, admin, reporter, refuge):
    author = make_user()
    text = publish(author, refuge, 'experience')
    assert resolve(admin, reported(reporter, 'experience', text), 'dismiss').json()['content_removed'] is False
    assert text in [e['id'] for e in reporter.get('/experiences/', params={'refuge_id': refuge}).json()['experiences']]
    assert author.get(f'/users/{author.uid}/moderation-notices/').json()['notices'] == []


def test_peticions_invalides(seeded, anonymous, admin, reporter):
    doubt = str(seed_id('dubte-aigua'))
    assert report(anonymous, 'doubt', doubt).status_code == 401
    for name, code in (('sense-edat', 'age_not_confirmed'), ('bloquejat', 'user_blocked')):
        assert report(seeded(name), 'doubt', doubt).json()['code'] == code
    for content_id in (UNKNOWN, 'no-uuid', str(seed_id('llac'))):
        response = report(reporter, 'doubt', content_id)
        assert (response.status_code, response.json()['code']) == (404, 'not_found')
    for body, field in (({'content_type': 'media'}, 'content_type'), ({'reason': 'x'}, 'reason'),
                        ({'reason': 'other'}, 'details'), ({'content_id': None}, 'content_id')):
        response = reporter.post(REPORTS, {'content_type': 'doubt', 'content_id': UNKNOWN, 'reason': 'hate_speech',
                                           **body})
        assert (response.status_code, list(response.json()['details'])) == (400, [field])
    for report_id in (UNKNOWN, 'no-uuid', str(seed_id('denuncia-pendent'))):           # l'última és d'una foto
        assert resolve(admin, report_id, 'remove').status_code == 404
