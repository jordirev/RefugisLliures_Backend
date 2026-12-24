"""Visites: inscriure-s'hi, canviar el nombre de persones, sortir-ne i consultar-les."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from apps.core.seeding import seed_id, seed_uid
from apps.core.timezone_utils import get_madrid_today

UNKNOWN = '00000000-0000-7000-8000-000000000000'
BAD_DATE = 'Format de data invàlid. Utilitza YYYY-MM-DD'
PAST = 'La data de la visita ha de ser igual o posterior a avui'
TOO_FAR = 'La data de la visita no pot ser a més de 12 mesos vista'
ALREADY, NOT_REGISTERED = 'Ja estàs registrat a aquesta visita', 'No estàs registrat a aquesta visita'


def day(offset):
    return (get_madrid_today() + timedelta(days=offset)).isoformat()


def in_12_months():
    today = get_madrid_today()
    try:
        return today.replace(year=today.year + 1)
    except ValueError:                                 # 29 de febrer
        return date(today.year + 1, 2, 28)


def visit_url(refuge, when):
    return f'/refuges/{refuge}/visits/{when}/'


def visits_of(client, refuge):
    response = client.get(f'/refuges/{refuge}/visits/')
    assert response.status_code == 200, response.text
    return {visit['date']: visit for visit in response.json()['result']}


def join(client, refuge, when, num_visitors=1):
    return client.post(visit_url(refuge, when), {'num_visitors': num_visitors})


@pytest.fixture(scope='module')
def me(make_user):
    return make_user()


@pytest.fixture(scope='module')
def shared_refuge(make_refuge):
    """Refugi on cada test fa servir dates diferents."""
    return make_refuge()


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded):
    llac = str(seed_id('llac'))
    assert visits_of(seeded('anna'), llac)[day(1)] == {
        'date': day(1), 'refuge_id': llac, 'total_visitors': 5, 'is_visitor': True, 'num_visitors': 2}
    carla = visits_of(seeded('carla'), llac)[day(1)]
    assert (carla['total_visitors'], carla['is_visitor'], carla['num_visitors']) == (5, False, 0)
    anna, vall = seeded('anna'), str(seed_id('vall'))
    assert visits_of(anna, vall) == {}                                                 # la d'ahir ja no surt al refugi
    own = anna.get(f'/users/{anna.uid}/visits/').json()['result']
    assert [(visit['date'], visit['refuge_id']) for visit in own] == [(day(1), llac), (day(-1), vall)]


def test_cicle_complet_de_dues_persones(make_user, refuge):
    one, two, when = make_user(), make_user(), day(3)

    response = join(one, refuge, when, 3)
    assert response.status_code == 201
    assert response.json() == {'message': 'Visita creada correctament', 'visit': {
        'date': when, 'refuge_id': refuge, 'total_visitors': 3, 'is_visitor': True, 'num_visitors': 3}}
    assert join(two, refuge, when, 2).json()['visit']['total_visitors'] == 5
    assert visits_of(one, refuge)[when]['num_visitors'] == 3

    response = one.patch(visit_url(refuge, when), {'num_visitors': 4})
    assert response.status_code == 200
    assert response.json() == {'message': 'Visita actualitzada correctament', 'visit': {
        'date': when, 'refuge_id': refuge, 'total_visitors': 6, 'is_visitor': True, 'num_visitors': 4}}

    response = two.delete(visit_url(refuge, when))
    assert (response.status_code, response.json()) == (200, {'message': 'Visitant eliminat correctament'})
    assert visits_of(one, refuge)[when]['total_visitors'] == 4
    for response in (two.delete(visit_url(refuge, when)), two.patch(visit_url(refuge, when), {'num_visitors': 1})):
        assert (response.status_code, response.json()) == (400, {'error': NOT_REGISTERED})

    assert one.delete(visit_url(refuge, when)).status_code == 200
    assert visits_of(one, refuge) == {}                                             # sense ningú, la visita desapareix
    assert one.delete(visit_url(refuge, when)).status_code == 404
    assert join(two, refuge, when).json()['visit']['total_visitors'] == 1              # i es pot tornar a crear


def test_no_es_pot_inscriure_dues_vegades(me, shared_refuge):
    assert join(me, shared_refuge, day(2)).status_code == 201
    response = join(me, shared_refuge, day(2), 9)
    assert (response.status_code, response.json()) == (400, {'error': ALREADY})
    assert visits_of(me, shared_refuge)[day(2)]['total_visitors'] == 1


def test_tres_persones_que_s_hi_apunten_alhora_comparteixen_la_visita(make_user, shared_refuge):
    clients = [make_user() for _ in range(3)]
    with ThreadPoolExecutor(3) as pool:
        codes = list(pool.map(lambda c: join(c, shared_refuge, day(20), 2).status_code, clients))
        assert codes == [201, 201, 201]
        assert visits_of(clients[0], shared_refuge)[day(20)]['total_visitors'] == 6
        codes = list(pool.map(lambda c: c.delete(visit_url(shared_refuge, day(20))).status_code, clients))
    assert codes == [200, 200, 200]
    assert day(20) not in visits_of(clients[0], shared_refuge)


def test_l_ordre_de_les_visites(user, refuge):
    """Al refugi, de la més propera a la més llunyana; les d'un usuari, al revés."""
    for offset in (2, 9, 5):
        assert join(user, refuge, day(offset)).status_code == 201
    response = user.get(f'/users/{user.uid}/visits/')
    assert response.status_code == 200
    assert [visit['date'] for visit in response.json()['result']] == [day(9), day(5), day(2)]
    assert list(visits_of(user, refuge)) == [day(2), day(5), day(9)]


def test_ningu_veu_les_visites_d_un_altre(me, admin):
    for client in (me, admin):
        assert client.get(f"/users/{seed_uid('anna')}/visits/").status_code == 403


@pytest.mark.parametrize('when, error', [
    (day(0), None), (in_12_months().isoformat(), None),
    (day(-1), PAST), ((in_12_months() + timedelta(days=1)).isoformat(), TOO_FAR), ('9999-12-31', TOO_FAR),
    ('20301231', BAD_DATE), ('2030-02-30', BAD_DATE), ('2030-1-1', BAD_DATE), ('dema', BAD_DATE),
])
def test_limits_de_la_data(me, shared_refuge, when, error):
    response = join(me, shared_refuge, when)
    if error is None:
        assert response.status_code == 201
    else:
        assert (response.status_code, response.json()) == (400, {'error': error})


def test_limits_del_nombre_de_persones(me, shared_refuge):
    url = visit_url(shared_refuge, day(4))
    assert join(me, shared_refuge, day(4), 1).status_code == 201
    assert me.patch(url, {'num_visitors': 100}).json()['visit']['total_visitors'] == 100
    for body in ({'num_visitors': value} for value in (0, 101, -1, 1.5, 'molts', '', None, [1], 10 ** 30)):
        for response in (me.post(url, body), me.patch(url, body)):
            assert (response.status_code, set(response.json()['error'])) == (400, {'num_visitors'}), body
    for body in ({}, []):
        assert me.post(url, body).status_code == me.patch(url, body).status_code == 400
    assert visits_of(me, shared_refuge)[day(4)]['num_visitors'] == 100
    assert me.patch(url, {'num_visitors': 1, 'user_uid': 'algu', 'date': day(5)}).json()['visit']['date'] == day(4)


def test_refugi_o_visita_inexistents(me, shared_refuge):
    for unknown in (UNKNOWN, 'no-es-un-uuid'):
        for response in (me.get(f'/refuges/{unknown}/visits/'), join(me, unknown, day(1))):
            assert (response.status_code, response.json()) == (404, {'error': f'Refugi amb ID {unknown} no trobat'})
    for refuge, when in ((shared_refuge, day(8)), (shared_refuge, 'dema'), (UNKNOWN, day(8))):
        response = me.patch(visit_url(refuge, when), {'num_visitors': 1})
        assert (response.status_code, response.json()) == (404, {'error': 'Visita o refugi no trobat'})
        response = me.delete(visit_url(refuge, when))
        assert (response.status_code, response.json()) == (404, {'error': 'Visita no trobada'})


def test_cal_token_i_nomes_hi_ha_aquests_metodes(anonymous, me, shared_refuge):
    listing, own = f'/refuges/{shared_refuge}/visits/', f'/users/{me.uid}/visits/'
    visit = visit_url(shared_refuge, day(1))
    for method, url in (('GET', listing), ('POST', visit), ('PATCH', visit), ('DELETE', visit), ('GET', own)):
        assert anonymous.request(method, url, json={'num_visitors': 1}).status_code == 401, (method, url)
    for method, url in (('POST', listing), ('GET', visit), ('PUT', visit), ('POST', own)):
        assert me.request(method, url, json={'num_visitors': 1}).status_code == 405, (method, url)


@pytest.mark.parametrize('who, error', [('sense-edat', 'age_not_confirmed'), ('bloquejat', 'user_blocked')])
def test_qui_no_pot_escriure_si_que_pot_llegir_i_sortir(seeded, who, error):
    client, refuge = seeded(who), seed_id('llac')
    for response in (join(client, refuge, day(1)), client.patch(visit_url(refuge, day(1)), {'num_visitors': 1})):
        assert response.status_code == 403
        assert response.json()['code'] == error
    assert client.get(f'/refuges/{refuge}/visits/').status_code == 200
    assert client.get(f'/users/{client.uid}/visits/').json() == {'result': []}
    assert client.delete(visit_url(refuge, day(1))).status_code == 400                 # no hi estava apuntat


def test_el_proces_diari_passa_la_visita_d_ahir_a_visitats(seeded, manage):
    """La visita d'ahir només la poden crear les seeds: el test treu el refugi de visitats i el procés l'hi torna."""
    anna, vall = seeded('anna'), str(seed_id('vall'))
    assert anna.delete(f'/users/{anna.uid}/visited-refuges/{vall}/').status_code == 204
    result = manage('process_yesterday_visits')
    assert result.returncode == 0, result.stderr
    assert vall in anna.get(f'/users/{anna.uid}/').json()['visited_refuges']
