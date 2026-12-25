"""Refugis preferits i visitats: dues llistes amb el mateix contracte."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from apps.core.e2e.plugin import make_image
from apps.core.seeding import seed_id, seed_name, seed_uid

UNKNOWN = '00000000-0000-7000-8000-000000000000'
LISTS = [('favorite-refuges', 'favourite_refuges'), ('visited-refuges', 'visited_refuges')]


def url(client, kind, refuge=None):
    return f'/users/{client.uid}/{kind}/' + (f'{refuge}/' if refuge else '')


def add(client, kind, refuge):
    return client.post(url(client, kind), {'refuge_id': refuge})


def ids(client, kind):
    response = client.get(url(client, kind))
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {'count', 'results'} and body['count'] == len(body['results'])
    return [refuge['id'] for refuge in body['results']]


@pytest.fixture(scope='module')
def full(make_refuge):
    """Refugi amb tots els camps que surten a les llistes."""
    return make_refuge(places=6, region='Seed', type='orri')


@pytest.fixture(scope='module')
def bare(make_refuge):
    return make_refuge()


@pytest.fixture(scope='module')
def me(make_user):
    return make_user()


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded):
    anna, llac = seeded('anna'), str(seed_id('llac'))
    results = {refuge['id']: refuge for refuge in anna.get(url(anna, 'favorite-refuges')).json()['results']}
    assert set(results) == {llac, str(seed_id('cim'))}
    assert len(results[llac].pop('images_metadata') or []) <= 1                        # les fotos són d'altres seeds
    assert results[llac] == {'id': llac, 'name': seed_name('llac'), 'type': 'non gardé', 'region': 'Seed', 'places': 8,
                             'coord': {'lat': 30.0, 'long': -40.0}}
    visited = {r['id']: r['visited_on'] for r in anna.get(url(anna, 'visited-refuges')).json()['results']}
    assert str(seed_id('vall')) in visited


@pytest.mark.parametrize('kind, field', LISTS)
def test_afegir_i_treure(user, full, bare, kind, field):
    assert ids(user, kind) == []
    response = add(user, kind, full)
    assert response.status_code == 200
    summary = response.json()
    detail = user.get(f'/refuges/{full}/').json()
    dates = {'visited_on': None} if kind == 'visited-refuges' else {}
    assert summary == {**dates, 'id': full, 'name': detail['name'], 'type': 'orri', 'region': 'Seed', 'places': 6,
                       'coord': detail['coord'], 'images_metadata': None}
    second = add(user, kind, bare).json()
    assert (second['id'], second['places'], second['region']) == (bare, None, None)
    # El més recent, primer
    assert user.get(url(user, kind)).json() == {'count': 2, 'results': [second, summary]}

    assert add(user, kind, full).status_code == 200      # repetir-ho no el mou ni duplica
    assert add(user, kind, full.upper().replace('-', '')).json()['id'] == full         # és el mateix UUID
    assert ids(user, kind) == [bare, full]
    own = user.get(f'/users/{user.uid}/').json()
    assert own[field] == [bare, full]
    assert [own[other] for _, other in LISTS if other != field] == [[]]                # les llistes no es barregen

    for _ in range(2):                                                                 # treure'l també es pot repetir
        response = user.delete(url(user, kind, full))
        assert (response.status_code, response.content) == (204, b'')
    assert ids(user, kind) == [bare]
    assert add(user, kind, full).status_code == 200
    assert ids(user, kind) == [full, bare]                          # tornar-lo a afegir sí que el mou


@pytest.mark.parametrize('kind', [kind for kind, _ in LISTS])
def test_refugi_inexistent_o_cos_invalid(me, kind):
    for refuge in (UNKNOWN, 'no-uuid', '7', 'refugi ñ 🏔'):
        for response in (add(me, kind, refuge), me.delete(url(me, kind, refuge))):
            assert response.status_code == 404
            assert response.json() == {'error': f'Refugi amb ID {refuge} no trobat'}
    for body in ({}, {'refuge_id': None}, {'refuge_id': ''}, {'refuge_id': [UNKNOWN]}, {'refuge_id': 'x' * 256},
                 {'refuge_id': 'a\x00b'}, {'refugi': UNKNOWN}):
        response = me.post(url(me, kind), body)
        assert response.status_code == 400, body
        assert set(response.json()['details']) == {'refuge_id'}
    assert set(me.post(url(me, kind), [UNKNOWN]).json()['details']) == {'non_field_errors'}
    assert ids(me, kind) == []


@pytest.mark.parametrize('kind', [kind for kind, _ in LISTS])
def test_la_llista_es_privada(me, admin, seeded, bare, kind):
    anna = seeded('anna')
    for client in (me, admin):
        assert client.get(url(anna, kind)).status_code == 403
        assert client.post(url(anna, kind), {'refuge_id': bare}).status_code == 403
        assert client.delete(url(anna, kind, bare)).status_code == 403
    for name in ('sense-edat', 'bloquejat'):                                           # aquí no cal edat ni estar net
        client = seeded(name)
        assert client.get(url(client, kind)).status_code == 200
        assert add(client, kind, UNKNOWN).status_code == 404
        assert client.delete(url(client, kind, bare)).status_code == 204


def test_afegir_lo_alhora_no_el_duplica(user, bare):
    ids(user, 'favorite-refuges')                                                      # ja té el token
    with ThreadPoolExecutor(3) as pool:
        codes = list(pool.map(lambda _: add(user, 'favorite-refuges', bare).status_code, range(3)))
    assert codes == [200, 200, 200]
    assert ids(user, 'favorite-refuges') == [bare]


def test_la_foto_es_la_darrera_visible(user, make_user, make_refuge, upload):
    refuge, reporter = make_refuge(), make_user()
    first, last = (upload(user, 'refuge', [make_image(size=(64, 48))], refuge_id=refuge).json()['uploaded'][0]
                   for _ in range(2))
    image, = add(user, 'favorite-refuges', refuge).json()['images_metadata']
    assert set(image) == {'key', 'url', 'thumb_url', 'media_type', 'width', 'height', 'blurhash', 'creator_uid',
                          'uploaded_at', 'taken_at', 'experience_id', 'external_source_url'}
    assert (image['key'], image['creator_uid']) == (last['key'], user.uid)

    response = reporter.post('/media/reports/', {'refuge_id': refuge, 'media_key': last['key'], 'reason': 'my_image'})
    assert response.json()['media_hidden'] is True
    result, = user.get(url(user, 'favorite-refuges')).json()['results']
    assert [image['key'] for image in result['images_metadata']] == [first['key']]     # l'oculta no surt ni a l'autor


def test_un_refugi_esborrat_desapareix_de_les_llistes(user, admin, make_refuge, bare):
    refuge = make_refuge()
    for kind, _ in LISTS:
        add(user, kind, bare)
        add(user, kind, refuge)
    proposal = user.post('/refuges-proposals/', {'action': 'delete', 'refuge_id': refuge}).json()
    assert admin.post(f"/refuges-proposals/{proposal['id']}/approve/").status_code == 200
    for kind, _ in LISTS:
        assert ids(user, kind) == [bare]
        assert user.delete(url(user, kind, refuge)).status_code == 404


def test_l_uid_de_la_url_ha_de_ser_el_del_token(me):
    for uid in (seed_uid('no-existeix'), me.uid.upper()):
        assert me.get(f'/users/{uid}/favorite-refuges/').status_code == 403


def test_la_data_de_visita_es_la_mes_recent(user, bare):
    def visit(**body):
        response = user.post(url(user, 'visited-refuges'), {'refuge_id': bare, **body})
        assert response.status_code == 200, response.text
        listed, = user.get(url(user, 'visited-refuges')).json()['results']
        assert listed == response.json()
        return listed['visited_on']

    assert visit(visited_on='2025-07-14') == '2025-07-14'
    assert visit() == visit(visited_on='2024-01-01') == '2025-07-14'
    assert visit(visited_on='2026-02-28') == '2026-02-28'
    for value in ('2999-01-01', '2026-02-30', '28/02/2026', '', 5):
        response = user.post(url(user, 'visited-refuges'), {'refuge_id': bare, 'visited_on': value})
        assert (response.status_code, set(response.json()['details'])) == (400, {'visited_on'}), value
