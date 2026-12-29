from datetime import timedelta

import pytest

from apps.core.seeding import seed_id, seed_uid
from apps.core.timezone_utils import get_madrid_today

UNKNOWN = '00000000-0000-7000-8000-000000000000'
URL, LINK = '/renovations/', 'https://seed.invalid/grup'
OVERLAP = 'Hi ha una altra reforma que se solapa temporalment en aquest refugi'
NOT_FOUND, REFUGE_NOT_FOUND = 'Reforma no trobada', 'Refugi no trobat'


def day(offset):
    return (get_madrid_today() + timedelta(days=offset)).isoformat()


def body_for(refuge, start=10, end=12, **fields):
    return {'refuge_id': str(refuge), 'ini_date': day(start), 'fin_date': day(end), 'description': 'Teulada nova',
            'group_link': LINK, **fields}


def create(client, refuge, start=10, end=12, **fields):
    response = client.post(URL, body_for(refuge, start, end, **fields))
    assert response.status_code == 201, response.text
    return response.json()


def one(renovation, *path):
    return f"{URL}{renovation['id']}/" + ''.join(f'{part}/' for part in path)


def join(client, renovation):
    return client.post(one(renovation, 'participants'))


def remove(client, renovation, uid):
    return client.delete(one(renovation, 'participants', uid))


def of_refuge(client, refuge, **params):
    response = client.get(f'/refuges/{refuge}/renovations/', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(renovations):
    return [renovation['id'] for renovation in renovations]


def without_link(renovation):
    return {name: value for name, value in renovation.items() if name != 'group_link'}


@pytest.fixture(scope='module')
def creator(make_user):
    return make_user()


@pytest.fixture(scope='module')
def guest(make_user):
    return make_user()


@pytest.fixture(scope='module')
def shared_refuge(make_refuge):
    return make_refuge()


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded, admin):
    future, past, llac, cim = (str(seed_id(n)) for n in ('reforma-futura', 'reforma-passada', 'llac', 'cim'))
    expected = {
        'id': future, 'creator_uid': seed_uid('anna'), 'refuge_id': llac, 'ini_date': day(20), 'fin_date': day(25),
        'description': 'Reforma de prova «reforma-futura»', 'materials_needed': 'Fusta i claus',
        'finished_at': None, 'participants_uids': [seed_uid('biel')]}
    for reader in (seeded('anna'), seeded('biel'), admin):
        assert reader.get(f'{URL}{future}/').json() == {
            **expected, 'group_link': 'https://seed.invalid/grup/reforma-futura'}
    for reader in (seeded('carla'), seeded('sense-edat'), seeded('bloquejat')):
        assert reader.get(f'{URL}{future}/').json() == expected
    active = ids(admin.get(URL).json())
    assert future in active and past not in active
    assert admin.get(f'{URL}{past}/').status_code == 200
    assert past in ids(of_refuge(admin, cim)) and past not in ids(of_refuge(admin, cim, active_only='true'))


def test_les_acabades_nomes_les_veu_qui_hi_era(seeded, make_user, refuge):
    past = str(seed_id('reforma-passada'))
    finished = {name: ids(seeded(name).get(f'{URL}finished/').json()) for name in ('anna', 'biel', 'carla')}
    detail = seeded('anna').get(f'{URL}{past}/').json()
    crew = {detail['creator_uid'], *detail['participants_uids']}
    for name, found in finished.items():
        assert (past in found) == (seed_uid(name) in crew), name
        assert str(seed_id('reforma-futura')) not in found
    newcomer = make_user()
    current = create(newcomer, refuge, 0, 0)
    assert newcomer.get(f'{URL}finished/').json() == []
    assert current['id'] in ids(newcomer.get(URL).json())


def test_cicle_complet_amb_l_enllac_nomes_per_a_qui_hi_participa(make_user, refuge, seeded, admin):
    creator, guest, start = make_user(), make_user(), day(10)
    renovation = create(creator, refuge, materials_needed='Fusta 🪵', creator_uid='algu-altre', participants_uids=['x'])
    assert renovation == {
        'id': renovation['id'], 'creator_uid': creator.uid, 'refuge_id': refuge, 'ini_date': start, 'fin_date': day(12),
        'description': 'Teulada nova', 'materials_needed': 'Fusta 🪵', 'finished_at': None,
        'participants_uids': [], 'group_link': LINK}
    for reader in (creator, admin):
        assert reader.get(one(renovation)).json() == renovation
    for reader in (guest, seeded('bloquejat'), seeded('sense-edat')):
        assert reader.get(one(renovation)).json() == without_link(renovation)
        assert of_refuge(reader, refuge) == [without_link(renovation)]
    assert without_link(renovation) in guest.get(URL).json()

    response = join(guest, renovation)
    joined = {**renovation, 'participants_uids': [guest.uid]}
    assert (response.status_code, response.json()) == (200, joined)
    assert of_refuge(guest, refuge) == [joined]
    for client in (creator, guest):
        assert client.get(f'/users/{client.uid}/').json()['num_renovated_refuges'] == 1

    response = creator.patch(one(renovation), {
        'description': 'Parets', 'materials_needed': None, 'fin_date': day(13), 'group_link': f'{LINK}/nou',
        'refuge_id': UNKNOWN, 'creator_uid': guest.uid})
    changed = {**joined, 'description': 'Parets', 'materials_needed': None, 'fin_date': day(13),
               'group_link': f'{LINK}/nou'}
    assert (response.status_code, response.json()) == (200, changed)
    assert guest.get(one(renovation)).json() == changed
    assert creator.patch(one(renovation), {}).json() == changed

    assert guest.delete(one(renovation)).status_code == 403
    response = creator.delete(one(renovation))
    assert (response.status_code, response.content) == (204, b'')
    assert creator.delete(one(renovation)).status_code == 404
    assert guest.get(one(renovation)).status_code == 404
    assert of_refuge(guest, refuge) == []
    assert guest.get(f'/users/{guest.uid}/').json()['num_renovated_refuges'] == 0


def test_apuntar_se_sortir_i_ser_expulsat(creator, guest, make_user, shared_refuge):
    other, renovation = make_user(), create(creator, shared_refuge)
    response = join(creator, renovation)
    assert (response.status_code, response.json()) == (
        400, {'error': 'El creador no pot unir-se a la seva pròpia reforma'})
    assert join(guest, renovation).status_code == 200
    assert join(other, renovation).json()['participants_uids'] == [guest.uid, other.uid]
    response = join(guest, renovation)
    assert (response.status_code, response.json()) == (409, {'error': "L'usuari ja és participant d'aquesta reforma"})

    for client, uid in ((guest, other.uid), (guest, creator.uid)):
        response = remove(client, renovation, uid)
        assert (response.status_code, response.json()) == (
            403, {'error': 'No tens permís per eliminar aquest participant'})
    response = remove(guest, renovation, guest.uid)
    assert response.status_code == 200
    assert response.json() == {**without_link(renovation), 'participants_uids': [other.uid]}
    not_there = (403, {'error': "L'usuari no és participant d'aquesta reforma"})
    for client, uid in ((guest, guest.uid), (creator, guest.uid), (creator, creator.uid), (creator, 'ningu'),
                        (creator, 'a%00b')):
        response = remove(client, renovation, uid)
        assert (response.status_code, response.json()) == not_there
    assert join(guest, renovation).json()['participants_uids'] == [other.uid, guest.uid]

    response = remove(creator, renovation, guest.uid)
    assert (response.status_code, response.json()) == (200, {**renovation, 'participants_uids': [other.uid]})
    response = join(guest, renovation)
    assert (response.status_code, response.json()) == (
        403, {'error': "Has estat expulsat d'aquesta reforma i no pots tornar a unir-t'hi"})
    assert guest.get(one(renovation)).json() == {**without_link(renovation), 'participants_uids': [other.uid]}
    assert remove(creator, renovation, guest.uid).status_code == 403
    assert creator.delete(one(renovation)).status_code == 204


def test_dues_reformes_no_es_poden_solapar(creator, guest, refuge, shared_refuge):
    middle = create(creator, refuge, 10, 12)
    for start, end in ((12, 20), (5, 10), (11, 11), (1, 30), (10, 12)):
        response = guest.post(URL, body_for(refuge, start, end))
        assert response.status_code == 409
        assert response.json() == {'error': OVERLAP, 'overlapping_renovation': without_link(middle)}
    before, after = create(guest, refuge, 0, 9), create(guest, refuge, 13, 13)
    elsewhere = create(guest, shared_refuge, 10, 12)
    assert ids(of_refuge(guest, refuge)) == [before['id'], middle['id'], after['id']]

    for fields, conflict in (({'fin_date': day(13)}, after), ({'ini_date': day(9)}, before),
                             ({'ini_date': day(13), 'fin_date': day(20)}, after)):
        response = creator.patch(one(middle), fields)
        assert (response.status_code, response.json()) == (
            409, {'error': OVERLAP, 'overlapping_renovation': without_link(conflict)})
    assert creator.get(one(middle)).json() == middle
    moved = creator.patch(one(middle), {'ini_date': day(11), 'fin_date': day(11)})
    assert (moved.status_code, moved.json()['ini_date'], moved.json()['fin_date']) == (200, day(11), day(11))
    assert create(guest, refuge, 12, 12)['ini_date'] == day(12)
    assert guest.delete(one(after)).status_code == 204
    assert creator.patch(one(middle), {'ini_date': day(13), 'fin_date': day(13)}).status_code == 200
    assert guest.delete(one(elsewhere)).status_code == 204


def test_nomes_les_vigents(creator, admin, refuge):
    today, future = create(creator, refuge, 0, 0), create(creator, refuge, 5, 6)
    active = creator.get(URL).json()
    assert {today['id'], future['id']} <= set(ids(active))
    assert [renovation['ini_date'] for renovation in active] == sorted(r['ini_date'] for r in active)
    assert all(renovation['fin_date'] >= day(0) for renovation in active)
    for params in ({}, {'active_only': 'true'}, {'active_only': '1'}, {'active_only': 'false'}, {'active_only': 'x'}):
        assert ids(of_refuge(admin, refuge, **params)) == [today['id'], future['id']]


@pytest.mark.parametrize('fields, field', [
    ({'ini_date': day(12), 'fin_date': day(10)}, 'fin_date'), ({'ini_date': day(-1)}, 'ini_date'),
    ({'ini_date': '2030-02-30'}, 'ini_date'), ({'fin_date': '31/12/2030'}, 'fin_date'),
    ({'ini_date': None}, 'ini_date'), ({'fin_date': 20301231}, 'fin_date'), ({'description': ''}, 'description'),
    ({'description': '  '}, 'description'),
    ({'description': None}, 'description'), ({'description': ['x']}, 'description'),
    ({'description': 'a\x00b'}, 'description'), ({'materials_needed': {'x': 1}}, 'materials_needed'),
    ({'group_link': ''}, 'group_link'), ({'group_link': None}, 'group_link'),
    ({'group_link': 'ftp://seed.invalid/x'}, 'group_link'), ({'group_link': 'javascript:alert(1)'}, 'group_link'),
    ({'group_link': 'grup'}, 'group_link'),
    ({'group_link': 'https://seed.invalid/' + 'x' * 2028}, 'group_link'),
], ids=lambda value: ascii(value)[:45])
def test_camps_invalids_en_crear_i_en_editar(creator, shared_refuge, editable, fields, field):
    for response in (creator.post(URL, body_for(shared_refuge, 40, 41, **fields)),
                     creator.patch(one(editable), fields)):
        assert response.status_code == 400
        assert response.json()['error'] == 'Dades invàlides'
        assert set(response.json()['details']) == {field}


@pytest.fixture(scope='module')
def editable(creator, make_refuge):
    return create(creator, make_refuge(), 10, 12)


def test_camps_que_falten_i_cossos_que_no_son_un_json_valid(creator, shared_refuge):
    response = creator.post(URL, {})
    assert response.status_code == 400
    assert set(response.json()['details']) == {'refuge_id', 'ini_date', 'fin_date', 'description', 'group_link'}
    for raw in ('no es json', '[1]', 'null'):
        assert creator.post(URL, data=raw, headers={'Content-Type': 'application/json'}).status_code == 400, raw
    assert of_refuge(creator, shared_refuge) == []


def test_limits_acceptats(creator, shared_refuge):
    link = 'http://seed.invalid/'.ljust(2048, 'x')
    renovation = create(creator, shared_refuge, 60, 400, description='ñ🏔' * 5000, group_link=link, materials_needed='')
    assert (renovation['description'], renovation['group_link'], renovation['materials_needed']) == (
        'ñ🏔' * 5000, link, '')
    assert creator.delete(one(renovation)).status_code == 204


def test_en_editar_una_sola_data_es_compara_amb_la_desada(creator, editable):
    for fields in ({'ini_date': day(13)}, {'fin_date': day(9)}):
        response = creator.patch(one(editable), fields)
        assert (response.status_code, response.json()) == (
            400, {'error': "La data d'inici no pot ser posterior a la data de finalització"})
    assert creator.get(one(editable)).json() == editable


def test_nomes_el_creador_edita_i_esborra(creator, guest, admin, editable):
    assert join(guest, editable).status_code == 200
    for client in (guest, admin):
        response = client.patch(one(editable), {'description': 'Meva'})
        assert (response.status_code, response.json()) == (403, {'error': 'Només el creador pot editar la reforma'})
        response = client.delete(one(editable))
        assert (response.status_code, response.json()) == (403, {'error': 'Només el creador pot eliminar la reforma'})
    assert remove(admin, editable, guest.uid).status_code == 403
    assert remove(guest, editable, guest.uid).status_code == 200
    assert creator.get(one(editable)).json() == editable


def photos_of(client, refuge):
    return [(photo['key'], photo['creator_uid'], photo['renovation_id'])
            for photo in client.get(f'/refuges/{refuge}/media/').json()['media']]


def test_acabar_la_i_penjar_hi_fotos(make_user, refuge, upload):
    creator, guest, visitor = make_user(), make_user(), make_user()
    renovation = create(creator, refuge, 0, 5)
    assert join(guest, renovation).status_code == 200
    ask = {'target': 'renovation', 'rights_confirmed': True, 'renovation_id': renovation['id'],
           'files': [{'content_type': 'image/jpeg', 'size': 9}]}
    early = guest.post('/media/upload-intents/', ask)
    assert (early.status_code, early.json()['code']) == (409, 'renovation_not_finished')

    assert guest.post(one(renovation, 'finish')).status_code == 403
    finished = creator.post(one(renovation, 'finish')).json()
    assert (finished['fin_date'], finished['participants_uids']) == (day(0), [guest.uid]) and finished['finished_at']
    assert creator.post(one(renovation, 'finish')).json() == finished
    assert renovation['id'] not in ids(creator.get(URL).json())
    for client in (creator, guest):
        assert ids(client.get(f'{URL}finished/').json()) == [renovation['id']]
    frozen = creator.patch(one(renovation), {'fin_date': day(9)})
    assert (frozen.status_code, frozen.json()['code']) == (409, 'renovation_finished')
    late = join(visitor, renovation)
    assert (late.status_code, late.json()['code']) == (409, 'renovation_finished')

    first = upload(guest, 'renovation', renovation_id=renovation['id']).json()['uploaded'][0]
    second = upload(creator, 'renovation', renovation_id=renovation['id'], refuge_id=refuge).json()['uploaded'][0]
    plain = upload(visitor, 'refuge', refuge_id=refuge).json()['uploaded'][0]
    outsider = visitor.post('/media/upload-intents/', ask)
    assert (outsider.status_code, outsider.json()['code']) == (403, 'not_participant')
    assert sorted(photos_of(visitor, refuge)) == sorted([
        (first['key'], guest.uid, renovation['id']), (second['key'], creator.uid, renovation['id'])]
        + [(plain['key'], visitor.uid, None)])

    assert create(visitor, refuge, 1, 2)['ini_date'] == day(1)
    assert guest.delete(f'/users/{guest.uid}/').status_code == 204
    assert first['key'] not in [key for key, *_ in photos_of(visitor, refuge)]
    assert creator.delete(one(renovation)).status_code == 204
    assert (second['key'], creator.uid, None) in photos_of(visitor, refuge)


def test_una_que_encara_no_ha_comencat_no_es_pot_acabar(creator, refuge):
    renovation = create(creator, refuge, 1, 2)
    response = creator.post(one(renovation, 'finish'))
    assert (response.status_code, response.json()['code']) == (409, 'renovation_not_started')
    assert creator.get(one(renovation)).json() == renovation


def test_el_proces_diari_tanca_les_que_han_passat_de_data(seeded, manage):
    past, future = (f'{URL}{seed_id(name)}/' for name in ('reforma-passada', 'reforma-futura'))
    for _ in range(2):
        result = manage('close_ended_renovations')
        assert result.returncode == 0, result.stderr
    closed = seeded('biel').get(past).json()
    assert closed['finished_at'] and closed['fin_date'] == day(-20)
    assert seeded('biel').get(future).json()['finished_at'] is None


def test_reforma_o_refugi_inexistents(creator):
    for wrong in (UNKNOWN, 'no-es-un-uuid', 'Xk29fjQ0aZ', '%00'):
        missing = {'id': wrong}
        for response in (creator.get(one(missing)), creator.patch(one(missing), {'description': 'x'}),
                         creator.delete(one(missing)), creator.post(one(missing, 'finish')),
                         join(creator, missing), remove(creator, missing, creator.uid)):
            assert (response.status_code, response.json()) == (404, {'error': NOT_FOUND})
        response = creator.get(f'/refuges/{wrong}/renovations/')
        assert (response.status_code, response.json()) == (404, {'error': REFUGE_NOT_FOUND})
    for wrong in (UNKNOWN, 'no-es-un-uuid'):
        response = creator.post(URL, body_for(wrong))
        assert (response.status_code, response.json()) == (404, {'error': REFUGE_NOT_FOUND})


def test_cal_token_i_perfil(anonymous, login, editable, shared_refuge):
    stranger = login(seed_uid('sense-perfil'))
    calls = [('GET', URL), ('POST', URL), ('GET', one(editable)), ('PATCH', one(editable)), ('DELETE', one(editable)),
             ('POST', one(editable, 'finish')), ('POST', one(editable, 'participants')), ('DELETE', one(editable, 'participants', stranger.uid)),
             ('GET', f'/refuges/{shared_refuge}/renovations/')]
    for method, path in calls:
        assert anonymous.request(method, path).status_code == 401, (method, path)
        response = stranger.request(method, path)
        assert (response.status_code, response.json()['code']) == (403, 'profile_required'), (method, path)


@pytest.mark.parametrize('who, error', [('sense-edat', 'age_not_confirmed'), ('bloquejat', 'user_blocked')])
def test_qui_no_pot_escriure_si_que_pot_llegir_i_esborrar(seeded, editable, shared_refuge, who, error):
    client = seeded(who)
    for response in (client.post(URL, body_for(shared_refuge)), client.post(URL, {}), join(client, editable),
                     client.post(one(editable, 'finish')), client.patch(one(editable), {'description': 'x'})):
        assert (response.status_code, response.json()['code']) == (403, error)
    for path in (URL, one(editable), f'/refuges/{shared_refuge}/renovations/'):
        assert client.get(path).status_code == 200
    for response in (client.delete(one(editable)), remove(client, editable, client.uid)):
        assert response.status_code == 403
        assert set(response.json()) == {'error'}


def test_metodes_no_permesos(creator, editable):
    for method, path in (('PUT', URL), ('DELETE', URL), ('POST', one(editable)), ('PUT', one(editable)),
                         ('GET', one(editable, 'finish')), ('GET', one(editable, 'participants')), ('GET', one(editable, 'participants', 'x')),
                         ('POST', f"/refuges/{editable['refuge_id']}/renovations/")):
        assert creator.request(method, path, json={}).status_code == 405, (method, path)
