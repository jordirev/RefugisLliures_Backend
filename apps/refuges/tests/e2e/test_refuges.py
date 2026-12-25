"""Catàleg de refugis: mapa, cerca amb filtres, detall segons qui mira i altitud."""
import re
import secrets
from types import SimpleNamespace

import pytest

from apps.core.seeding import seed_id, seed_name, seed_uid
from apps.core.timezone_utils import get_madrid_today

UNKNOWN = '00000000-0000-7000-8000-000000000000'
AMENITIES = ('manque_un_mur', 'cheminee', 'poele', 'couvertures', 'latrines', 'bois', 'eau', 'matelas', 'couchage',
             'bas_flancs', 'lits', 'mezzanine_etage')
DETAIL_FIELDS = {'id', 'name', 'coord', 'altitude', 'places', 'info_comp', 'description', 'links', 'type',
                 'modified_at', 'region', 'departement', 'condition'}
POINT_FIELDS = {'id', 'name', 'coord', 'geohash'}


def info_comp(**on):
    return {**dict.fromkeys(AMENITIES, 0), **on}


def ocean():
    return {'lat': -(10 + secrets.randbelow(30_000) / 1000), 'long': -(10 + secrets.randbelow(15_000) / 1000)}


def results(client, **params):
    response = client.get('/refuges/', params=params)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {'count', 'results'}
    assert body['count'] == len(body['results'])
    return body['results']


@pytest.fixture(scope='module')
def catalog(make_user, admin):
    """Tres refugis amb una paraula única al nom: `tarn` (complet), `cabana` (amb zeros) i `buit` (només nom i lloc)."""
    author, word = make_user(), secrets.token_hex(8)
    payloads = {
        'tarn': {'name': seed_name(f'Estanyol Tàrteres {word}'), 'coord': ocean(), 'altitude': 2100, 'places': 8,
                 'type': 'orri', 'condition': 3, 'region': 'Seed Aran', 'departement': 'Seed Ariège',
                 'description': 'Vora l’estany 🏔', 'info_comp': {'cheminee': 1, 'eau': 1, 'lits': 0},
                 'links': [f'https://seed.invalid/{word}/z', f'https://seed.invalid/{word}/a']},
        'cabana': {'name': seed_name(f'Cabana {word}'), 'coord': ocean(), 'altitude': 2200, 'places': 0,
                   'type': 'fermée', 'condition': 0},
        'buit': {'name': seed_name(f'Barraca {word}'), 'coord': ocean()},
    }
    ids = {}
    for key, payload in payloads.items():
        response = author.post('/refuges-proposals/', {'action': 'create', 'payload': payload})
        assert response.status_code == 201, response.text
        proposal = response.json()['id']
        assert admin.post(f'/refuges-proposals/{proposal}/approve/').status_code == 200
        ids[key] = next(p['refuge_id'] for p in author.get('/my-refuges-proposals/').json() if p['id'] == proposal)
    return SimpleNamespace(word=word, author=author, payloads=payloads, ids=ids)


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(anonymous):
    llac = str(seed_id('llac'))
    refuge = anonymous.get(f'/refuges/{llac}/').json()
    assert refuge.pop('condition') in (1, 2)                   # 2 si les seeds d'`experiences` també hi són
    assert refuge == {
        'id': llac, 'name': seed_name('llac'), 'coord': {'lat': 30.0, 'long': -40.0}, 'altitude': 2100, 'places': 8,
        'info_comp': info_comp(cheminee=1, eau=1), 'description': 'Refugi de prova «llac»',
        'links': ['https://seed.invalid/llac/info', 'https://seed.invalid/llac/mapa'], 'type': 'non gardé',
        'modified_at': None, 'region': 'Seed', 'departement': 'Seed'}


@pytest.mark.parametrize('accept, description', [
    ('ca', '«llac» en català'), ('ca-ES,ca;q=0.9,en;q=0.5', '«llac» en català'), ('en-GB', '«llac» in English'),
    ('es', 'Refugi de prova «llac»'), ('fr', 'Refugi de prova «llac»'), ('de', 'Refugi de prova «llac»'),
    ('de,en;q=0.3', '«llac» in English'), ('???', 'Refugi de prova «llac»'),
])
def test_la_descripcio_arriba_en_l_idioma_de_l_app(anonymous, accept, description):
    llac, headers = str(seed_id('llac')), {'Accept-Language': accept}
    detail = anonymous.get(f'/refuges/{llac}/', headers=headers)
    assert detail.json()['description'] == description
    assert 'accept-language' in detail.headers['Vary'].lower()
    found = anonymous.get('/refuges/', params={'name': seed_name('llac')}, headers=headers).json()['results']
    assert next(refuge for refuge in found if refuge['id'] == llac)['description'] == description


def test_el_mapa_porta_tots_els_refugis_i_nomes_el_que_cal_per_pintar_los(anonymous, catalog):
    points = results(anonymous)
    assert all(set(point) == POINT_FIELDS and set(point['coord']) == {'lat', 'long'} for point in points)
    by_id = {point['id']: point for point in points}
    for key, refuge in catalog.ids.items():
        point = by_id[refuge]
        assert point['name'] == catalog.payloads[key]['name']
        assert point['coord'] == pytest.approx(catalog.payloads[key]['coord'])
        assert re.fullmatch('[0-9b-hjkmnp-z]{5}', point['geohash'])


@pytest.mark.parametrize('params', [
    {'name': '', 'type': '', 'condition': '', 'places_min': '', 'altitude_max': ''}, {'name': '  ', 'type': ' , '},
    {'desconegut': 'x'},
])
def test_filtres_buits_o_desconeguts_son_el_mapa(anonymous, params):
    points = results(anonymous, **params)
    assert str(seed_id('llac')) in {point['id'] for point in points}
    assert set(points[0]) == POINT_FIELDS


def test_detall_segons_qui_mira(anonymous, seeded, admin, login, catalog):
    today, word, tarn = get_madrid_today().isoformat(), catalog.word, catalog.ids['tarn']
    full = {**catalog.payloads['tarn'], 'id': tarn, 'info_comp': info_comp(cheminee=1, eau=1), 'modified_at': today,
            'links': [f'https://seed.invalid/{word}/z', f'https://seed.invalid/{word}/a']}
    full['coord'] = pytest.approx(full['coord'])
    empty = {'id': catalog.ids['buit'], 'name': seed_name(f'Barraca {word}'), 'altitude': None, 'places': None,
             'coord': pytest.approx(catalog.payloads['buit']['coord']), 'info_comp': info_comp(), 'description': '',
             'links': [], 'type': 'non gardé', 'modified_at': today, 'region': None, 'departement': None,
             'condition': None}
    assert set(full) == DETAIL_FIELDS
    for refuge in (full, empty):
        assert anonymous.get(f"/refuges/{refuge['id']}/").json() == refuge
        assert anonymous.get(f"/refuges/{refuge['id'].upper()}/").json() == refuge
    for reader in (seeded('carla'), seeded('bloquejat'), seeded('sense-edat'), login(seed_uid('sense-perfil'))):
        assert reader.get(f'/refuges/{tarn}/').json() == {**full, 'images_metadata': []}
    assert admin.get(f'/refuges/{tarn}/').json() == {**full, 'images_metadata': [], 'visitors': []}


def test_nomes_l_admin_veu_qui_hi_ha_estat(anonymous, admin, catalog):
    author, cabana = catalog.author, catalog.ids['cabana']
    visited = f'/users/{author.uid}/visited-refuges/'
    assert author.post(visited, {'refuge_id': cabana}).status_code == 200
    assert admin.get(f'/refuges/{cabana}/').json()['visitors'] == [author.uid]
    found = {refuge['id']: refuge for refuge in results(admin, name=catalog.word)}
    assert found[cabana]['visitors'] == [author.uid]
    assert found[catalog.ids['buit']]['visitors'] == []
    assert 'visitors' not in author.get(f'/refuges/{cabana}/').json()
    assert 'visitors' not in anonymous.get(f'/refuges/{cabana}/').json()
    assert author.delete(f'{visited}{cabana}/').status_code == 204
    assert admin.get(f'/refuges/{cabana}/').json()['visitors'] == []


def test_la_cerca_dona_refugis_complets_segons_qui_mira(anonymous, seeded, admin, catalog):
    for client, extra in ((anonymous, set()), (seeded('carla'), {'images_metadata'}),
                          (admin, {'images_metadata', 'visitors'})):
        found = results(client, name=catalog.word)
        assert {refuge['id'] for refuge in found} == set(catalog.ids.values())
        for refuge in found:
            assert set(refuge) == DETAIL_FIELDS | extra
            assert refuge == client.get(f"/refuges/{refuge['id']}/").json()


@pytest.mark.parametrize('query', ['Estanyol Tàrteres {}', 'ESTANYOL TARTERES {}', '  estanyol tarteres {}  ',
                                   'éstanyòl tarteres {}', 'estanyl tarteres {}'])
def test_cerca_per_nom_sense_accents_ni_majuscules_i_amb_errades(anonymous, catalog, query):
    assert results(anonymous, name=query.format(catalog.word))[0]['id'] == catalog.ids['tarn']


@pytest.mark.parametrize('query', ['%', '_', '\\', "' OR 1=1 --", '%%%', '🏔'])
def test_els_comodins_i_el_sql_son_text(anonymous, catalog, query):
    assert not set(catalog.ids.values()) & {refuge['id'] for refuge in results(anonymous, name=query)}


@pytest.mark.parametrize('params, expected', [
    ({'type': 'orri'}, {'tarn'}), ({'type': ' orri , fermée,'}, {'tarn', 'cabana'}), ({'type': 'non gardé'}, {'buit'}),
    ({'condition': '3'}, {'tarn'}), ({'condition': '0'}, {'cabana'}), ({'condition': '0, 3'}, {'tarn', 'cabana'}),
    ({'condition': '1,2'}, set()),
    ({'altitude_min': 2100}, {'tarn', 'cabana'}), ({'altitude_min': 2101}, {'cabana'}),
    ({'altitude_max': 2100}, {'tarn'}), ({'altitude_max': 2099}, set()),
    ({'altitude_min': 2200, 'altitude_max': 2200}, {'cabana'}), ({'altitude_min': 0, 'altitude_max': 8848},
                                                                 {'tarn', 'cabana'}),
    ({'places_min': 0}, {'tarn', 'cabana'}), ({'places_max': 0}, {'cabana'}), ({'places_min': 8}, {'tarn'}),
    ({'places_min': 9}, set()), ({'places_max': 7}, {'cabana'}), ({'places_max': 2 ** 31 - 1}, {'tarn', 'cabana'}),
    ({'type': 'orri', 'condition': '3', 'altitude_min': 2000, 'places_max': 8}, {'tarn'}),
    ({'type': 'orri', 'condition': '0'}, set()),
])
def test_filtres_combinats_amb_el_nom(anonymous, catalog, params, expected):
    found = {refuge['id'] for refuge in results(anonymous, name=catalog.word, **params)}
    assert found == {catalog.ids[key] for key in expected}


def test_filtres_sense_nom(anonymous, catalog):
    found = results(anonymous, type='orri', altitude_min=2100, altitude_max=2100)
    assert catalog.ids['tarn'] in {refuge['id'] for refuge in found}
    assert all((refuge['type'], refuge['altitude']) == ('orri', 2100) for refuge in found)


@pytest.mark.parametrize('params, field', [
    ({'condition': '4'}, 'condition'), ({'condition': '-1'}, 'condition'), ({'condition': '1.5'}, 'condition'),
    ({'condition': '1,bona'}, 'condition'), ({'type': 'hotel'}, 'type'), ({'type': 'orri,hotel'}, 'type'),
    ({'type': 'ORRI'}, 'type'), ({'altitude_min': 3000, 'altitude_max': 1000}, 'altitude_min'),
    ({'places_min': 5, 'places_max': 4}, 'places_min'), ({'places_max': 2 ** 31}, 'places_max'), ({'altitude_max': 8849}, 'altitude_max'),
    ({'altitude_min': -1}, 'altitude_min'), ({'altitude_min': 1.5}, 'altitude_min'), ({'places_min': -1}, 'places_min'),
    ({'places_max': 'moltes'}, 'places_max'), ({'name': 'a\x00b'}, 'name'),
])
def test_filtres_invalids(anonymous, params, field):
    response = anonymous.get('/refuges/', params=params)
    assert response.status_code == 400
    assert response.json()['error'] == 'Invalid query parameters'
    assert set(response.json()['details']) == {field}


@pytest.mark.parametrize('refuge', [UNKNOWN, 'no-es-un-uuid', 'Xk29fjQ0aZ', f'{UNKNOWN}0', '%00'])
def test_refugi_inexistent_o_id_mal_format(anonymous, refuge):
    response = anonymous.get(f'/refuges/{refuge}/')
    assert response.status_code == 404
    assert response.json() == {'error': 'Refugi not found'}


def test_el_cataleg_no_s_escriu_directament_ni_sent_admin(admin, anonymous, catalog):
    refuge = f"/refuges/{catalog.ids['buit']}/"
    for method, path in (('POST', '/refuges/'), ('PUT', '/refuges/'), ('DELETE', '/refuges/'), ('POST', refuge),
                         ('PUT', refuge), ('PATCH', refuge), ('DELETE', refuge)):
        assert admin.request(method, path, json={'name': 'Canviat'}).status_code == 405, (method, path)
    assert anonymous.delete(refuge).status_code == 405
    assert anonymous.get(refuge).json()['name'] == catalog.payloads['buit']['name']


def test_altitud_d_un_punt(seeded):
    """La dona un tercer (Open-Elevation o, si falla, Open-Meteo): si no respon cap, la resposta ha de ser el 500 documentat."""
    response = seeded('anna').get('/refuges/elevation/', params={'lat': 42.63, 'lng': 0.65})
    if response.status_code == 200:
        assert set(response.json()) == {'elevation'}
        assert response.json()['elevation'] is None or isinstance(response.json()['elevation'], int)
    else:
        assert response.status_code == 500
        assert response.json() == {'error': "Error en obtenir l'altitud del proveïdor extern",
                                   'error_id': response.json()['error_id']}


@pytest.mark.parametrize('params', [
    {}, {'lat': 42}, {'lng': 1}, {'lat': '', 'lng': 1}, {'lat': 'nord', 'lng': 1}, {'lat': 'nan', 'lng': 1},
    {'lat': 'inf', 'lng': 1}, {'lat': 90.01, 'lng': 0}, {'lat': -90.01, 'lng': 0}, {'lat': 0, 'lng': 180.01},
    {'lat': 0, 'lng': -180.01},
])
def test_altitud_amb_coordenades_invalides(seeded, params):
    response = seeded('anna').get('/refuges/elevation/', params=params)
    assert response.status_code == 400
    assert set(response.json()) == {'error'}
