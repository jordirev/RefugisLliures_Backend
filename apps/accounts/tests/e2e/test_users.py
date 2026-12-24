"""Perfil d'usuari: alta, consulta, edició i confirmació de l'edat."""
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

from apps.core.seeding import seed_id, seed_uid
from apps.core.timezone_utils import get_madrid_today

OWN_FIELDS = {'uid', 'username', 'avatar_metadata', 'language', 'favourite_refuges', 'visited_refuges',
              'uploaded_photos_keys', 'num_shared_experiences', 'num_renovated_refuges', 'created_at', 'age_confirmed'}
ADULT = '1990-05-01'


def turned_16(days_left=0):
    """Data de naixement de qui fa 16 anys d'aquí a `days_left` dies."""
    today = get_madrid_today()
    return (today.replace(year=today.year - 16) + timedelta(days=days_left)).isoformat()


def day(offset):
    return (get_madrid_today() + timedelta(days=offset)).isoformat()


def profile(client):
    response = client.get(f'/users/{client.uid}/')
    assert response.status_code == 200, response.text
    return response.json()


def assert_rejected(response, field):
    assert response.status_code == 400, response.text
    assert response.json()['error'] == 'Dades invàlides'
    assert set(response.json()['details']) == {field}


@pytest.fixture(scope='module')
def me(make_user):
    """Usuari per als casos que no deixen rastre o que tant li fa com queda el perfil."""
    return make_user()


@pytest.fixture(scope='module')
def newcomer(login):
    """Compte de Firebase sense perfil: cap test que el fa servir no l'arriba a crear."""
    return login(seed_uid('e2e-nouvingut'))


@pytest.fixture
def new_account(login):
    """Compte de Firebase acabat de fer, encara sense perfil."""
    return login(seed_uid(f'e2e-{secrets.token_hex(6)}'))


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded):
    anna = seeded('anna')
    own = profile(anna)
    assert set(own) == OWN_FIELDS
    assert (own['uid'], own['username'], own['language'], own['age_confirmed']) == (anna.uid, 'Seed anna', 'en', True)
    assert set(own['favourite_refuges']) == {str(seed_id('llac')), str(seed_id('cim'))}
    assert str(seed_id('vall')) in own['visited_refuges']
    avatar = own['avatar_metadata']
    assert avatar['key'] == f"users-avatars/{anna.uid}/{seed_id('avatar-anna')}.webp"
    assert (avatar['media_type'], avatar['width'], avatar['height'], avatar['creator_uid']) == (
        'image', 256, 256, anna.uid)
    assert avatar['thumb_url'] == avatar['url']
    assert profile(seeded('sense-edat'))['age_confirmed'] is False
    assert profile(seeded('bloquejat'))['username'] == 'Seed bloquejat'   # un bloquejat encara veu el seu perfil


def test_d_un_altre_nomes_se_n_veu_el_nom_i_l_avatar(seeded, admin, me):
    for client in (me, admin, seeded('sense-edat'), seeded('bloquejat')):
        response = client.get(f"/users/{seed_uid('biel')}/")
        assert response.status_code == 200
        assert response.json() == {'uid': seed_uid('biel'), 'username': 'Seed biel', 'avatar_metadata': None}
    assert set(me.get(f"/users/{seed_uid('anna')}/").json()) == {'uid', 'username', 'avatar_metadata'}


def test_alta_completa(new_account):
    before = datetime.now().astimezone()
    response = new_account.post('/users/', {
        'username': '  Júlia Ñandú 山 🏔  ', 'language': ' CA ', 'birth_date': ADULT,
        'uid': seed_uid('anna'), 'is_blocked': True, 'num_shared_experiences': 9, 'role': 'admin'})
    assert response.status_code == 201
    body = response.json()
    created_at = datetime.fromisoformat(body['created_at'])
    assert abs(created_at - before) < timedelta(minutes=5)
    assert body == {
        'uid': new_account.uid, 'username': 'Júlia Ñandú 山 🏔', 'avatar_metadata': None, 'language': 'ca',
        'favourite_refuges': [], 'visited_refuges': [], 'uploaded_photos_keys': [], 'num_shared_experiences': 0,
        'num_renovated_refuges': 0, 'created_at': body['created_at'], 'age_confirmed': True}
    assert profile(new_account) == body

    response = new_account.post('/users/', {'username': 'Un altre', 'language': 'es'})
    assert response.status_code == 409
    assert response.json() == {'error': f'Usuari amb UID {new_account.uid} ja existeix'}
    assert profile(new_account) == body                                   # el segon intent no canvia res


def test_alta_sense_dades(new_account):
    response = new_account.post('/users/', {})
    assert response.status_code == 201
    body = response.json()
    assert (body['username'], body['language'], body['age_confirmed']) == ('', 'en', False)


def test_tres_altes_alhora_nomes_en_creen_una(new_account):
    profile_missing = new_account.get(f'/users/{new_account.uid}/')       # i de passada ja té el token
    assert profile_missing.json()['code'] == 'profile_required'
    with ThreadPoolExecutor(3) as pool:
        answers = pool.map(lambda n: new_account.post('/users/', {'username': f'Alta {n}'}), range(3))
    assert sorted(answer.status_code for answer in answers) == [201, 409, 409]


@pytest.mark.parametrize('body, field', [
    ({'username': 'a'}, 'username'), ({'username': ' a '}, 'username'), ({'username': 'x' * 256}, 'username'),
    ({'username': None}, 'username'), ({'username': ['Anna']}, 'username'), ({'username': 'a\x00b'}, 'username'),
    ({'username': 'a\ud800b'}, 'username'),
    ({'language': 'xx'}, 'language'), ({'language': ''}, 'language'), ({'language': None}, 'language'),
    ({'language': 'catalanes'}, 'language'), ({'language': {'code': 'ca'}}, 'language'),
    ({'birth_date': '01/05/1990'}, 'birth_date'), ({'birth_date': '1990-02-30'}, 'birth_date'),
    ({'birth_date': '1990-05-01T00:00:00'}, 'birth_date'), ({'birth_date': ''}, 'birth_date'),
    ({'birth_date': None}, 'birth_date'), ({'birth_date': 19900501}, 'birth_date'),
    ({'birth_date': '1899-12-31'}, 'birth_date'), ({'birth_date': day(1)}, 'birth_date'),
    (['Anna'], 'non_field_errors'),
])
def test_alta_amb_dades_invalides(newcomer, body, field):
    assert_rejected(newcomer.post('/users/', body), field)


def test_un_menor_no_es_pot_donar_d_alta(newcomer):
    for birth_date in (turned_16(days_left=1), day(0)):
        response = newcomer.post('/users/', {'username': 'Menor', 'birth_date': birth_date})
        assert response.status_code == 403
        assert set(response.json()) == {'error', 'code', 'message'}
        assert response.json()['code'] == 'underage'
    response = newcomer.get(f'/users/{newcomer.uid}/')
    assert (response.status_code, response.json()['code']) == (403, 'profile_required')


def test_el_cos_ha_de_ser_json(newcomer, me):
    broken = {'data': '{"username": ', 'headers': {'Content-Type': 'application/json'}}
    text = {'data': 'username=Anna', 'headers': {'Content-Type': 'text/plain'}}
    for send in (lambda **kw: newcomer.post('/users/', **kw), lambda **kw: me.patch(f'/users/{me.uid}/', **kw)):
        assert send(**broken).status_code == 400
        assert send(**text).status_code == 415


def test_editar_un_camp_no_toca_l_altre(user):
    path, before = f'/users/{user.uid}/', profile(user)
    response = user.patch(path, {'language': 'fr'})
    assert response.status_code == 200
    assert response.json() == {**before, 'language': 'fr'}
    response = user.patch(path, {'username': 'Nou Nom', 'uid': 'algu', 'age_confirmed': False, 'created_at': None})
    assert response.json() == {**before, 'language': 'fr', 'username': 'Nou Nom'}
    assert user.patch(path, {'username': 'Tots dos', 'language': 'ES'}).json() == {
        **before, 'language': 'es', 'username': 'Tots dos'}
    assert user.patch(path, {'username': ''}).json()['username'] == ''    # es pot deixar sense nom
    assert profile(user) == {**before, 'language': 'es', 'username': ''}


@pytest.mark.parametrize('username, saved', [
    ('ab', 'ab'), ('x' * 255, 'x' * 255), ('  Pep  ', 'Pep'), ('   ', ''), ("L'Àvia <b>🏔</b>", "L'Àvia <b>🏔</b>"),
    ('نور', 'نور'), (12345, '12345')])
def test_noms_valids(me, username, saved):
    response = me.patch(f'/users/{me.uid}/', {'username': username})
    assert (response.status_code, response.json()['username']) == (200, saved)
    assert me.get(f'/users/{me.uid}/').json()['username'] == saved


@pytest.mark.parametrize('body, field', [
    ({}, 'non_field_errors'), ({'nom': 'Anna', 'uid': 'algu'}, 'non_field_errors'), ([], 'non_field_errors'),
    ({'username': 'a'}, 'username'), ({'username': 'x' * 256}, 'username'), ({'username': None}, 'username'),
    ({'username': 'a\x00b'}, 'username'), ({'language': 'xx'}, 'language'), ({'language': None}, 'language'),
    ({'username': 'Correcte', 'language': 'xx'}, 'language'),
])
def test_edicio_amb_dades_invalides(me, body, field):
    assert_rejected(me.patch(f'/users/{me.uid}/', body), field)
    assert profile(me)['username'] != 'Correcte'


def test_ningu_edita_el_perfil_d_un_altre(me, admin, seeded):
    biel = seed_uid('biel')
    for client in (me, admin):
        assert client.patch(f'/users/{biel}/', {'username': 'Hack'}).status_code == 403
        assert client.patch(f'/users/{biel}/age-confirmation/', {'birth_date': ADULT}).status_code == 403
        assert client.delete(f'/users/{biel}/').status_code == 403
        assert client.patch('/users/no-existeix/', {'username': 'Hack'}).status_code == 403
    assert me.get(f'/users/{biel}/').json()['username'] == 'Seed biel'
    blocked = seeded('bloquejat')                                         # el bloqueig no impedeix editar el perfil
    assert blocked.patch(f'/users/{blocked.uid}/', {}).status_code == 400


@pytest.mark.parametrize('uid', ['no-existeix', 'SEED-ANNA', 'ñandú 🏔', '%00', "' OR 1=1 --", 'x' * 500])
def test_usuari_inexistent(me, uid):
    response = me.get(f'/users/{uid}/')
    assert response.status_code == 404
    assert set(response.json()) == {'error'}


def test_metodes_no_permesos(me):
    for method, path in (('GET', '/users/'), ('PUT', f'/users/{me.uid}/'), ('POST', f'/users/{me.uid}/'),
                         ('PATCH', f'/users/{me.uid}/avatar/'), ('GET', f'/users/{me.uid}/age-confirmation/'),
                         ('PUT', f'/users/{me.uid}/favorite-refuges/'),
                         ('DELETE', f'/users/{me.uid}/visited-refuges/')):
        assert me.request(method, path).status_code == 405, (method, path)


def test_confirmar_l_edat_obre_el_que_la_demana(make_user, refuge):
    user = make_user(birth_date=None)
    path, visit = f'/users/{user.uid}/age-confirmation/', f'/refuges/{refuge}/visits/{day(3)}/'
    before = profile(user)
    assert before['age_confirmed'] is False
    assert user.post(visit, {'num_visitors': 1}).json()['code'] == 'age_not_confirmed'

    response = user.patch(path, {'birth_date': turned_16(days_left=1)})
    assert (response.status_code, response.json()['code']) == (403, 'underage')
    assert profile(user)['age_confirmed'] is False

    response = user.patch(path, {'birth_date': turned_16(), 'age_threshold': 3})
    assert response.status_code == 200
    assert response.json() == {**before, 'age_confirmed': True}           # la data de naixement no surt enlloc
    assert user.post(visit, {'num_visitors': 1}).status_code == 201

    assert user.patch(path, {'birth_date': '1900-01-01'}).status_code == 200                    # es pot repetir
    assert user.patch(path, {'birth_date': day(0)}).status_code == 403
    assert profile(user)['age_confirmed'] is True


@pytest.mark.parametrize('body', [
    {}, [], {'birth_date': None}, {'birth_date': ''}, {'birth_date': '01/01/1990'}, {'birth_date': '1990-13-01'},
    {'birth_date': 1990}, {'birth_date': '1899-12-31'}, {'birth_date': day(1)}])
def test_confirmar_l_edat_amb_dades_invalides(me, body):
    field = 'birth_date' if isinstance(body, dict) else 'non_field_errors'
    assert_rejected(me.patch(f'/users/{me.uid}/age-confirmation/', body), field)
