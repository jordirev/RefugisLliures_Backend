"""Experiències: crear, llistar, editar i esborrar, i el vot de cadascuna a la condició del refugi."""
import secrets
from datetime import datetime

import pytest

from apps.core.seeding import seed_id, seed_uid

UNKNOWN = '00000000-0000-7000-8000-000000000000'


def experiences_of(client, refuge):
    response = client.get('/experiences/', params={'refuge_id': refuge})
    assert response.status_code == 200, response.text
    return response.json()['experiences']


def share(client, refuge, condition=2, comment='Bon refugi', **fields):
    response = client.post('/experiences/', {'refuge_id': refuge, 'comment': comment, 'condition': condition, **fields})
    assert response.status_code == 201, response.text
    return response.json()['experience']


def url_of(experience):
    return f"/experiences/{experience['id']}/"


def edit(client, experience, **fields):
    response = client.patch(url_of(experience), fields)
    assert response.status_code == 200, response.text
    return response.json()['experience']


@pytest.fixture(scope='module')
def shared(make_user, make_refuge):
    """Autora, refugi i experiència per als casos que no arriben a escriure res."""
    author, refuge = make_user(), make_refuge()
    return author, refuge, share(author, refuge)


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded, anonymous):
    llac = str(seed_id('llac'))
    listed = {e['id']: e for e in experiences_of(seeded('carla'), llac)}
    for name, condition in (('anna', 3), ('biel', 1)):
        experience = listed[str(seed_id(f'experiencia-{name}'))]
        assert (experience['creator_uid'], experience['refuge_id'], experience['condition'], experience['comment']) == (
            seed_uid(name), llac, condition, f'Experiència de prova de {name}')
    photo, = listed[str(seed_id('experiencia-anna'))]['images_metadata']
    assert photo['key'] == f"refugis-lliures/{llac}/{seed_id('foto-experiencia')}.webp"
    assert photo['experience_id'] == str(seed_id('experiencia-anna'))
    assert listed[str(seed_id('experiencia-biel'))]['images_metadata'] == []
    assert anonymous.get(f'/refuges/{llac}/').json()['condition'] == 2                     # la mitjana de 3 i 1


def test_cicle_complet_de_dues_persones(make_user, admin, refuge):
    one, two = make_user(), make_user()
    assert experiences_of(one, refuge) == []

    first = share(one, refuge, 3, '  Molt net \n')
    assert first == {'id': first['id'], 'refuge_id': refuge, 'creator_uid': one.uid, 'comment': 'Molt net',
                     'modified_at': first['modified_at'], 'condition': 3, 'visited_on': None,
                     'images_metadata': []}
    assert datetime.fromisoformat(first['modified_at']).utcoffset().total_seconds() in (3600, 7200)      # Madrid
    second = share(two, refuge, 1)
    assert experiences_of(one, refuge) == experiences_of(two, refuge) == [second, first]    # la més recent primer

    edited = edit(one, first, comment='Ara hi ha goteres', condition=0)
    assert edited == {**first, 'comment': 'Ara hi ha goteres', 'condition': 0, 'modified_at': edited['modified_at']}
    assert datetime.fromisoformat(edited['modified_at']) > datetime.fromisoformat(second['modified_at'])
    assert experiences_of(two, refuge) == [edited, second]                             # editada, torna a ser la primera
    touched = edit(two, second)                                                             # sense canvis també compta
    assert touched == {**second, 'modified_at': touched['modified_at']}
    assert experiences_of(one, refuge) == [touched, edited]

    corrected = edit(admin, first, comment='Text moderat')
    assert (corrected['creator_uid'], corrected['comment'], corrected['condition']) == (one.uid, 'Text moderat', 0)

    for client, experience in ((one, first), (admin, second)):
        response = client.delete(url_of(experience))
        assert response.status_code == 200
        assert response.json() == {'success': True, 'message': 'Experiència eliminada correctament'}
        for again in (client.delete(url_of(experience)), client.patch(url_of(experience), {'condition': 1})):
            assert (again.status_code, again.json()) == (404, {'error': 'Experience not found'})
    assert experiences_of(one, refuge) == []


def test_nomes_l_autor_o_un_admin_poden_tocar_una_experiencia(shared, user, seeded):
    author, refuge, experience = shared
    responses = [user.patch(url_of(experience), {'comment': 'No és meva', 'condition': 0}),
                 user.delete(url_of(experience)), seeded('bloquejat').delete(url_of(experience)),
                 seeded('sense-edat').delete(url_of(experience))]
    for response in responses:                                       # bloqueig i edat no compten per esborrar
        assert response.status_code == 403
        assert (response.json()['error'], response.json()['code']) == ('not_owner', 'not_owner')
    assert experience in experiences_of(author, refuge)


def test_la_condicio_del_refugi_es_la_mitjana_dels_vots(make_user, anonymous, refuge):
    one, two = make_user(), make_user()

    def condition():
        return anonymous.get(f'/refuges/{refuge}/').json()['condition']

    assert condition() is None
    first = share(one, refuge, 3)
    assert condition() == 3
    second = share(two, refuge, 2)
    assert condition() == 2                                          # 2,5: els mitjos van al parell
    edit(two, second, comment='Només el text')
    edit(two, second, condition=2)
    assert condition() == 2
    edit(two, second, condition=3)
    assert condition() == 3
    edit(one, first, condition=0)
    assert condition() == 2                                          # 1,5
    assert one.delete(url_of(first)).status_code == 200
    assert condition() == 2                                          # esborrar no retira el vot...
    share(two, refuge, 0)                                            # ...i una persona pot votar més d'una vegada
    assert condition() == 1                                          # (1,5 · 2 + 0) / 3; sense el vot esborrat seria 2
    assert two.delete(f'/users/{two.uid}/').status_code == 204
    assert experiences_of(one, refuge) == []                         # amb el compte se'n van les experiències
    assert condition() == 1


def test_una_proposta_amb_condicio_reinicia_la_mitjana(user, admin, make_refuge):
    refuge = make_refuge(condition=2)

    def condition():
        return user.get(f'/refuges/{refuge}/').json()['condition']

    experience = share(user, refuge, 3)
    assert condition() == 2                                          # 2,5: la condició de la proposta és el primer vot
    proposal = user.post('/refuges-proposals/', {
        'refuge_id': refuge, 'action': 'update', 'payload': {'condition': 0}}).json()
    assert admin.post(f"/refuges-proposals/{proposal['id']}/approve/").status_code == 200
    assert condition() == 0
    edit(user, experience, condition=2)
    assert condition() == 1                                          # el vot era d'abans: compta com un de nou
    edit(user, experience, condition=0)
    assert condition() == 0                                          # i ara ja només s'ajusta
    share(user, refuge, 3)
    assert condition() == 1                                          # (0 · 2 + 3) / 3: no queda res del vot d'abans


def test_efectes_al_perfil_i_a_la_cerca(user, make_refuge):
    refuge = make_refuge()
    name = user.get(f'/refuges/{refuge}/').json()['name']

    def found(condition):
        results = user.get('/refuges/', params={'name': name, 'condition': condition}).json()['results']
        return refuge in [result['id'] for result in results]

    assert not found('0,1,2,3')                                      # sense cap vot no té condició
    experience = share(user, refuge, 1)
    share(user, refuge, 1)
    assert found('1') and not found('0,2,3')
    profile = user.get(f'/users/{user.uid}/').json()
    assert profile['num_shared_experiences'] == 2
    assert profile['visited_refuges'] == []                          # valorar un refugi no el marca com a visitat
    user.delete(url_of(experience))
    assert user.get(f'/users/{user.uid}/').json()['num_shared_experiences'] == 1


def test_els_camps_que_no_tocen_s_ignoren(shared):
    author, refuge, _ = shared
    extra = {'id': UNKNOWN, 'creator_uid': seed_uid('anna'), 'modified_at': '2000-01-01T00:00:00Z',
             'images_metadata': [{'key': 'x'}]}
    response = author.post('/experiences/', {**extra, 'refuge_id': refuge, 'comment': 'Hola', 'condition': 1})
    created = response.json()['experience']
    edited = edit(author, created, **extra, refuge_id=str(seed_id('llac')))
    for experience in (created, edited):
        assert experience['id'] != UNKNOWN and not experience['modified_at'].startswith('2000')
        assert (experience['creator_uid'], experience['refuge_id'], experience['images_metadata']) == (
            author.uid, refuge, [])


@pytest.mark.parametrize('field, sent, stored', [
    ('comment', ' L·lac <b>ñ</b> \'; DROP --\n雪 🏔️ مأوى ', 'L·lac <b>ñ</b> \'; DROP --\n雪 🏔️ مأوى'),
    ('comment', 'x', 'x'), ('comment', ' ' + '🏔' * 2000 + ' ', '🏔' * 2000), ('comment', 7, '7'),
    ('condition', 0, 0), ('condition', 3, 3), ('condition', '2', 2), ('condition', 2.0, 2),
    ('visited_on', '2025-08-15', '2025-08-15'), ('visited_on', None, None),
], ids=['unicode', 'un-caracter', '2000-caracters', 'numero', 'minim', 'maxim', 'text-numeric', 'decimal-enter',
        'data', 'sense-data'])
def test_valors_valids(shared, field, sent, stored):
    author, refuge, _ = shared
    created = share(author, refuge, **{field: sent})
    assert created[field] == stored
    other = share(author, refuge, condition=1, comment='Abans')
    assert edit(author, other, **{field: sent})[field] == stored
    assert [e[field] for e in experiences_of(author, refuge)[:2]] == [stored, stored]


@pytest.mark.parametrize('field, value', [
    ('comment', ''), ('comment', ' \t\r\n\u00a0'), ('comment', None), ('comment', 'x' * 2001), ('comment', 'a\x00b'),
    ('comment', '\ud800'), ('comment', True), ('comment', ['a']),
    ('condition', -1), ('condition', 4), ('condition', None), ('condition', 2.5), ('condition', True),
    ('condition', ''), ('condition', 'bé'), ('condition', [1]), ('condition', 10 ** 30),
    ('visited_on', '2999-01-01'), ('visited_on', '2025-02-30'), ('visited_on', ''), ('visited_on', 20250815),
], ids=['buit', 'blancs', 'nul', '2001-caracters', 'NUL', 'surrogat', 'boolea', 'llista', 'negativa', '4', 'nul', '2,5',
        'boolea', 'buida', 'paraula', 'llista', 'enorme', 'data-futura', 'data-impossible', 'data-buida',
        'data-numero'])
def test_valors_invalids(shared, field, value):
    author, refuge, experience = shared
    body = {'refuge_id': refuge, 'comment': 'Hola', 'condition': 1, field: value}
    for response in (author.post('/experiences/', body), author.patch(url_of(experience), {field: value}),
                     author.patch(f'/experiences/{UNKNOWN}/', {field: value})):             # 400 abans que 404
        assert response.status_code == 400
        assert response.json()['error'] == 'Dades invàlides'
        assert list(response.json()['details']) == [field]


def test_cossos_incomplets_o_que_no_son_json(shared):
    author, refuge, experience = shared
    body = {'refuge_id': refuge, 'comment': 'Hola', 'condition': 1}
    for missing in body:
        response = author.post('/experiences/', {k: v for k, v in body.items() if k != missing})
        assert response.status_code == 400
        assert list(response.json()['details']) == [missing]
    json_header = {'headers': {'Content-Type': 'application/json'}}
    for method, url in (('POST', '/experiences/'), ('PATCH', url_of(experience))):
        for kwargs in ({'json': []}, {'json': 'text'}, {'data': b'{"comment": ', **json_header}):
            assert author.request(method, url, **kwargs).status_code == 400, kwargs
        assert author.request(method, url, data=body).status_code == 415                    # formulari
        assert author.request(method, url, files={'foto': b'x'}, data=body).status_code == 415
    assert experience in experiences_of(author, refuge)


@pytest.mark.parametrize('refuge_id, code', [
    (UNKNOWN, 404), ('no-es-uuid', 404), ('a\x00', 404), (5, 404), ('x' * 100, 404), ('x' * 101, 400), ('', 400),
    (None, 400), ([], 400)])
def test_refuge_id_incorrecte_en_crear(shared, refuge_id, code):
    response = shared[0].post('/experiences/', {'refuge_id': refuge_id, 'comment': 'Hola', 'condition': 1})
    assert response.status_code == code
    if code == 404:
        assert response.json() == {'error': 'Refuge not found'}
    else:
        assert list(response.json()['details']) == ['refuge_id']


def test_refugis_i_experiencies_inexistents(shared):
    author, refuge, _ = shared
    for params in ({}, {'refuge_id': ''}):
        response = author.get('/experiences/', params=params)
        assert response.status_code == 400 and 'refuge_id' in response.json()['error']
    for bad in (UNKNOWN, 'no-es-uuid', 'a\x00', "' OR 1=1 --"):
        response = author.get('/experiences/', params={'refuge_id': bad})
        assert (response.status_code, response.json()) == (404, {'error': 'Refuge not found'})
    for bad in (UNKNOWN, 'no-es-uuid'):
        for response in (author.patch(f'/experiences/{bad}/', {'condition': 1}), author.delete(f'/experiences/{bad}/')):
            assert (response.status_code, response.json()) == (404, {'error': 'Experience not found'})
    assert experiences_of(author, refuge.upper()) == experiences_of(author, refuge)         # el mateix UUID


def endpoints(refuge, experience):
    """Tots els endpoints: `(mètode, URL, cos, és una escriptura de contingut)`."""
    return [('GET', f'/experiences/?refuge_id={refuge}', None, False),
            ('POST', '/experiences/', {'refuge_id': refuge, 'comment': 'Hola', 'condition': 0}, True),
            ('PATCH', url_of(experience), {'condition': 0}, True),
            ('DELETE', url_of(experience), None, False)]


def test_cal_token_i_perfil(shared, anonymous, login):
    author, refuge, experience = shared
    without_profile = login(seed_uid(f'e2e-{secrets.token_hex(6)}'))
    for method, url, body, _ in endpoints(refuge, experience):
        assert anonymous.request(method, url, json=body).status_code == 401, (method, url)
        response = without_profile.request(method, url, json=body)
        assert (response.status_code, response.json()['code']) == (403, 'profile_required'), (method, url)
    assert experience in experiences_of(author, refuge)


@pytest.mark.parametrize('who, error', [('sense-edat', 'age_not_confirmed'), ('bloquejat', 'user_blocked')])
def test_qui_no_pot_escriure_si_que_pot_llegir(shared, seeded, who, error):
    _, refuge, experience = shared
    for method, url, body, writes in endpoints(refuge, experience):
        if writes:
            for sent in (body, {'condition': 9}):                                  # el permís, abans que el cos
                response = seeded(who).request(method, url, json=sent)
                assert (response.status_code, response.json()['code']) == (403, error), (method, url)
    assert experience in experiences_of(seeded(who), refuge)


def test_metodes_que_no_existeixen(shared):
    author, _, experience = shared
    for methods, url in ((('PUT', 'PATCH', 'DELETE'), '/experiences/'), (('GET', 'POST', 'PUT'), url_of(experience))):
        for method in methods:
            assert author.request(method, url, json={'comment': 'Hola'}).status_code == 405, (method, url)
