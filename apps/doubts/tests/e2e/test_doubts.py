"""Dubtes: preguntar, respondre, replicar, llistar el fil i esborrar-ne el que és propi."""
import secrets
from datetime import datetime

import pytest

from apps.core.seeding import seed_id, seed_uid

UNKNOWN = '00000000-0000-7000-8000-000000000000'
BAD_IDS = (UNKNOWN, 'no-es-uuid')


def doubts_of(client, refuge):
    response = client.get('/doubts/', params={'refuge_id': refuge})
    assert response.status_code == 200, response.text
    return response.json()


def ask(client, refuge, message='Hi ha aigua?'):
    response = client.post('/doubts/', {'refuge_id': refuge, 'message': message})
    assert response.status_code == 201, response.text
    return response.json()


def reply(client, doubt, message='Sí', parent=None):
    """Resposta al dubte o, amb `parent`, rèplica a una altra resposta."""
    response = client.post(answers_url(doubt, parent), {'message': message})
    assert response.status_code == 201, response.text
    return response.json()


def doubt_url(doubt):
    return f"/doubts/{doubt['id']}/"


def answers_url(doubt, answer=None):
    return f"{doubt_url(doubt)}answers/{answer['id'] + '/' if answer else ''}"


@pytest.fixture(scope='module')
def thread(make_user, make_refuge):
    """Autora, refugi, dubte i resposta per als casos que no arriben a escriure res."""
    author, refuge = make_user(), make_refuge()
    doubt = ask(author, refuge)
    return author, refuge, doubt, reply(author, doubt)


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded):
    doubt = next(d for d in doubts_of(seeded('carla'), seed_id('llac')) if d['id'] == str(seed_id('dubte-aigua')))
    answers = sorted(doubt.pop('answers'), key=lambda answer: answer['parent_answer_id'] is not None)
    assert datetime.fromisoformat(doubt.pop('created_at')).tzinfo
    assert doubt == {'id': str(seed_id('dubte-aigua')), 'refuge_id': str(seed_id('llac')), 'answers_count': 2,
                     'creator_uid': seed_uid('anna'), 'message': "Hi ha aigua a l'estiu?"}
    assert [(a['id'], a['creator_uid'], a['message'], a['parent_answer_id']) for a in answers] == [
        (str(seed_id('resposta-1')), seed_uid('biel'), 'Sí, a la font del costat.', None),
        (str(seed_id('resposta-2')), seed_uid('anna'), 'Moltes gràcies!', str(seed_id('resposta-1')))]
    alone = next(d for d in doubts_of(seeded('carla'), seed_id('cim')) if d['id'] == str(seed_id('dubte-sol')))
    assert (alone['answers_count'], alone['answers']) == (0, [])


def test_fil_complet_entre_dues_persones(make_user, refuge):
    one, two = make_user(), make_user()
    assert doubts_of(one, refuge) == []

    doubt = ask(one, refuge)
    assert doubt == {'id': doubt['id'], 'refuge_id': refuge, 'creator_uid': one.uid, 'message': 'Hi ha aigua?',
                     'created_at': doubt['created_at'], 'answers_count': 0, 'answers': []}
    assert datetime.fromisoformat(doubt['created_at']).utcoffset().total_seconds() in (3600, 7200)       # Madrid
    first = reply(two, doubt, 'Sí, a la font')
    assert first == {'id': first['id'], 'creator_uid': two.uid, 'message': 'Sí, a la font',
                     'created_at': first['created_at'], 'parent_answer_id': None}
    second = reply(one, doubt, 'Mercès', first)
    assert second['parent_answer_id'] == first['id']
    third = reply(two, doubt, 'De res', second)
    other = reply(one, doubt, 'També al riu')
    newer = ask(two, refuge, 'I llenya?')

    # El més nou primer; les respostes, una llista plana de la més antiga a la més nova
    expected = [newer, {**doubt, 'answers_count': 4, 'answers': [first, second, third, other]}]
    assert doubts_of(one, refuge) == doubts_of(two, refuge) == expected

    # Esborrar una resposta s'endú tot el que en penja, també el que han escrit els altres
    assert two.delete(answers_url(doubt, first)).status_code == 204
    left = doubts_of(one, refuge)[1]
    assert (left['answers_count'], left['answers']) == (1, [other])
    for gone in (first, third):
        assert two.delete(answers_url(doubt, gone)).json() == {'error': 'Answer not found'}
        assert two.post(answers_url(doubt, gone), {'message': 'Hola?'}).status_code == 404

    response = one.delete(doubt_url(doubt))
    assert (response.status_code, response.content) == (204, b'')
    assert doubts_of(two, refuge) == [newer]
    assert one.delete(doubt_url(doubt)).status_code == 404
    assert one.delete(answers_url(doubt, other)).json() == {'error': 'Doubt not found'}
    assert two.post(answers_url(doubt), {'message': 'Hola?'}).status_code == 404


def test_cadascu_esborra_nomes_el_que_es_seu_i_l_admin_tot(make_user, seeded, admin, refuge):
    asker, answerer = make_user(), make_user()
    doubt = ask(asker, refuge)
    answer = reply(answerer, doubt)
    own = reply(asker, doubt, 'No cal, gràcies')

    # Ni l'autora del dubte pot esborrar respostes d'altri. Bloqueig i edat no compten per esborrar
    forbidden = [(asker, answers_url(doubt, answer)), (answerer, doubt_url(doubt)), (answerer, answers_url(doubt, own)),
                 (seeded('bloquejat'), doubt_url(doubt)), (seeded('sense-edat'), answers_url(doubt, answer))]
    for client, url in forbidden:
        response = client.delete(url)
        assert response.status_code == 403
        assert (response.json()['error'], response.json()['code']) == ('not_owner', 'not_owner')
    assert doubts_of(asker, refuge)[0]['answers'] == [answer, own]

    assert admin.delete(answers_url(doubt, answer)).status_code == 204
    assert doubts_of(asker, refuge)[0]['answers'] == [own]
    assert admin.delete(doubt_url(doubt)).status_code == 204
    assert doubts_of(asker, refuge) == []


def test_una_resposta_nomes_existeix_dins_del_seu_dubte(thread):
    author, refuge, doubt, answer = thread
    other = ask(author, refuge, 'Un altre dubte')
    response = author.post(answers_url(other, answer), {'message': 'Hola'})
    assert (response.status_code, response.json()) == (404, {'error': 'Parent answer not found'})
    response = author.delete(answers_url(other, answer))
    assert (response.status_code, response.json()) == (404, {'error': 'Answer not found'})
    assert answer in next(d for d in doubts_of(author, refuge) if d['id'] == doubt['id'])['answers']


def test_els_camps_que_no_tocen_s_ignoren(thread):
    user, refuge, *_ = thread
    extra = {'id': UNKNOWN, 'creator_uid': seed_uid('anna'), 'created_at': '2000-01-01T00:00:00Z', 'answers_count': 9,
             'answers': [{'message': 'falsa'}], 'parent_answer_id': UNKNOWN}
    doubt = user.post('/doubts/', {**extra, 'refuge_id': refuge, 'message': 'Hola'}).json()
    answer = user.post(answers_url(doubt), {**extra, 'message': 'Hola'}).json()
    assert (doubt['answers_count'], doubt['answers'], answer['parent_answer_id']) == (0, [], None)
    for item in (doubt, answer):
        assert item['id'] != UNKNOWN and item['creator_uid'] == user.uid and not item['created_at'].startswith('2000')


@pytest.mark.parametrize('sent, stored', [
    ('  \n Hi ha\n\taigua? \r\n', 'Hi ha\n\taigua?'),
    ('L·lac <b>ñ</b> \'; DROP TABLE -- 雪 🏔️ مأوى', 'L·lac <b>ñ</b> \'; DROP TABLE -- 雪 🏔️ مأوى'),
    ('x', 'x'), (' ' + '🏔' * 2000 + ' ', '🏔' * 2000), (7, '7'),
], ids=['blancs', 'unicode', 'un-caracter', '2000-caracters', 'numero'])
def test_missatges_valids(thread, sent, stored):
    author, refuge, doubt, answer = thread
    created = ask(author, refuge, sent)
    assert created['message'] == stored
    assert reply(author, doubt, sent)['message'] == stored
    assert reply(author, doubt, sent, answer)['message'] == stored
    assert next(d for d in doubts_of(author, refuge) if d['id'] == created['id'])['message'] == stored


@pytest.mark.parametrize('body', [
    {}, {'message': ''}, {'message': ' \t\r\n\u00a0'}, {'message': None}, {'message': 'x' * 2001},
    {'message': 'a\x00b'}, {'message': '\ud800'}, {'message': True}, {'message': ['a']}, {'message': {'a': 1}},
], ids=['absent', 'buit', 'blancs', 'nul', '2001-caracters', 'NUL', 'surrogat', 'boolea', 'llista', 'objecte'])
def test_missatges_invalids(thread, body):
    author, refuge, doubt, answer = thread
    unknown = f'/doubts/{UNKNOWN}/answers/'                                                 # 400 abans que 404
    for url in ('/doubts/', answers_url(doubt), answers_url(doubt, answer), unknown):
        response = author.post(url, {'refuge_id': refuge, **body})
        assert response.status_code == 400
        assert response.json()['error'] == 'Dades invàlides'
        assert list(response.json()['details']) == ['message']


@pytest.mark.parametrize('kwargs', [
    {'json': []}, {'json': 'text'}, {'data': b'{"message": ', 'headers': {'Content-Type': 'application/json'}},
    {'data': b'', 'headers': {'Content-Type': 'application/json'}},
], ids=['llista', 'text', 'json-trencat', 'buit'])
def test_cossos_que_no_son_un_objecte_json(thread, kwargs):
    author, _, doubt, _ = thread
    assert author.post('/doubts/', **kwargs).status_code == 400
    assert author.post(answers_url(doubt), **kwargs).status_code == 400


@pytest.mark.parametrize('refuge_id, code', [
    (UNKNOWN, 404), ('no-es-uuid', 404), ('a\x00', 404), (5, 404), ('x' * 100, 404), ('x' * 101, 400), ('', 400),
    (None, 400), ([], 400)])
def test_refuge_id_incorrecte_en_crear(thread, refuge_id, code):
    response = thread[0].post('/doubts/', {'refuge_id': refuge_id, 'message': 'Hola'})
    assert response.status_code == code
    if code == 404:
        assert response.json() == {'error': 'Refuge not found'}
    else:
        assert list(response.json()['details']) == ['refuge_id']


def test_llistar_vol_un_refugi_que_existeixi(thread):
    author, refuge, _, _ = thread
    for params in ({}, {'refuge_id': ''}):
        response = author.get('/doubts/', params=params)
        assert response.status_code == 400 and 'refuge_id' in response.json()['error']
    for bad in (*BAD_IDS, 'a\x00', "' OR 1=1 --"):
        response = author.get('/doubts/', params={'refuge_id': bad})
        assert (response.status_code, response.json()) == (404, {'error': 'Refuge not found'})
    assert doubts_of(author, refuge.upper()) == doubts_of(author, refuge)                  # el mateix UUID


def test_dubtes_i_respostes_inexistents(thread):
    author, _, doubt, _ = thread
    for bad in BAD_IDS:
        cases = [('DELETE', f'/doubts/{bad}/', 'Doubt not found'),
                 ('POST', f'/doubts/{bad}/answers/', 'Doubt not found'),
                 ('POST', f'/doubts/{bad}/answers/{bad}/', 'Doubt not found'),
                 ('DELETE', f'/doubts/{bad}/answers/{bad}/', 'Doubt not found'),
                 ('POST', f"{answers_url(doubt)}{bad}/", 'Parent answer not found'),
                 ('DELETE', f"{answers_url(doubt)}{bad}/", 'Answer not found')]
        for method, url, error in cases:
            response = author.request(method, url, json={'message': 'Hola'})
            assert (response.status_code, response.json()) == (404, {'error': error}), (method, url)


def endpoints(refuge, doubt, answer):
    """Tots els endpoints: `(mètode, URL, cos, és una escriptura de contingut)`."""
    return [('GET', f'/doubts/?refuge_id={refuge}', None, False),
            ('POST', '/doubts/', {'refuge_id': refuge, 'message': 'Hola'}, True),
            ('DELETE', doubt_url(doubt), None, False),
            ('POST', answers_url(doubt), {'message': 'Hola'}, True),
            ('POST', answers_url(doubt, answer), {'message': 'Hola'}, True),
            ('DELETE', answers_url(doubt, answer), None, False)]


def test_cal_token_i_perfil(thread, anonymous, login):
    author, refuge, doubt, answer = thread
    without_profile = login(seed_uid(f'e2e-{secrets.token_hex(6)}'))
    before = doubts_of(author, refuge)
    for method, url, body, _ in endpoints(refuge, doubt, answer):
        assert anonymous.request(method, url, json=body).status_code == 401, (method, url)
        response = without_profile.request(method, url, json=body)
        assert (response.status_code, response.json()['code']) == (403, 'profile_required'), (method, url)
    assert doubts_of(author, refuge) == before


@pytest.mark.parametrize('who, error', [('sense-edat', 'age_not_confirmed'), ('bloquejat', 'user_blocked')])
def test_qui_no_pot_escriure_si_que_pot_llegir(thread, seeded, who, error):
    author, refuge, doubt, answer = thread
    before = doubts_of(author, refuge)
    for method, url, body, writes in endpoints(refuge, doubt, answer):
        if writes:
            for sent in (body, {}):                                                # el permís, abans que el cos
                response = seeded(who).request(method, url, json=sent)
                assert (response.status_code, response.json()['code']) == (403, error), url
    assert doubts_of(seeded(who), refuge) == before


def test_metodes_que_no_existeixen(thread):
    author, _, doubt, answer = thread
    cases = [(('PUT', 'PATCH', 'DELETE'), '/doubts/'), (('GET', 'POST', 'PUT', 'PATCH'), doubt_url(doubt)),
             (('GET', 'DELETE', 'PATCH'), answers_url(doubt)), (('GET', 'PUT', 'PATCH'), answers_url(doubt, answer))]
    for methods, url in cases:
        for method in methods:
            assert author.request(method, url, json={'message': 'Editat'}).status_code == 405, (method, url)


def test_amb_el_compte_s_esborren_els_seus_dubtes_i_respostes(make_user, refuge):
    leaver, stays = make_user(), make_user()
    own, other = ask(leaver, refuge), ask(stays, refuge)
    reply(stays, own)
    answer = reply(leaver, other)
    reply(stays, other, 'Gràcies', answer)
    kept = reply(stays, other, 'Ja ho he trobat')
    assert leaver.delete(f'/users/{leaver.uid}/').status_code == 204
    assert doubts_of(stays, refuge) == [{**other, 'answers_count': 1, 'answers': [kept]}]


def test_amb_el_refugi_s_esborren_els_seus_dubtes(user, admin, refuge):
    doubt = ask(user, refuge)
    proposal = user.post('/refuges-proposals/', {'refuge_id': refuge, 'action': 'delete', 'comment': 'Ja no hi és'})
    assert proposal.status_code == 201, proposal.text
    assert admin.post(f"/refuges-proposals/{proposal.json()['id']}/approve/").status_code == 200
    assert user.get('/doubts/', params={'refuge_id': refuge}).status_code == 404
    assert user.delete(doubt_url(doubt)).status_code == 404
