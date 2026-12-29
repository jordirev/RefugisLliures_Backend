import secrets
from datetime import datetime, timedelta

import pytest
import requests

from apps.core.seeding import seed_id, seed_name, seed_uid
from apps.core.timezone_utils import get_madrid_today

UNKNOWN = '00000000-0000-7000-8000-000000000000'
URL, MINE = '/refuges-proposals/', '/my-refuges-proposals/'
AMENITIES = ('manque_un_mur', 'cheminee', 'poele', 'couvertures', 'latrines', 'bois', 'eau', 'matelas', 'couchage',
             'bas_flancs', 'lits', 'mezzanine_etage')
NOT_FOUND = {'error': 'Proposal not found', 'code': 'proposal_not_found'}
DUPLICATES = 'Hi ha refugis a menys de 500 m amb un nom semblant. Comprova que no sigui el mateix.'
LINK_USED = 'A link of the proposal already belongs to another refuge'


def new_payload(**fields):
    coord = {'lat': -(10 + secrets.randbelow(30_000) / 1000), 'long': -(10 + secrets.randbelow(15_000) / 1000)}
    return {'name': seed_name(f'e2e {secrets.token_hex(6)}'), 'coord': coord, **fields}


def send(client, action, **body):
    return client.post(URL, {'action': action, **body})


def propose(client, action, **body):
    response = send(client, action, **body)
    assert response.status_code == 201, response.text
    return response.json()


def review(client, proposal, verdict, body=None):
    return client.post(f"{URL}{proposal['id']}/{verdict}/", body)


def approve(admin, proposal):
    response = review(admin, proposal, 'approve')
    assert response.status_code == 200, response.text
    assert response.json() == {'message': 'Proposal approved successfully'}


def mine(client, **params):
    response = client.get(MINE, params=params)
    assert response.status_code == 200, response.text
    return {proposal['id']: proposal for proposal in response.json()}


def of_refuge(admin, refuge, **params):
    response = admin.get(URL, params={'refuge-id': refuge, **params})
    assert response.status_code == 200, response.text
    return {proposal['id']: proposal for proposal in response.json()}


def detail(client, refuge):
    response = client.get(f'/refuges/{refuge}/')
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(scope='module')
def author(make_user):
    return make_user()


@pytest.fixture(scope='module')
def shared_refuge(make_refuge):
    return make_refuge()


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(admin, seeded):
    cim, anna, biel = str(seed_id('cim')), seed_uid('anna'), seed_uid('biel')
    create, update, delete, rejected = (
        str(seed_id(f'proposta-{name}')) for name in ('crear', 'canviar', 'esborrar', 'rebutjada'))
    found = of_refuge(admin, cim)
    assert [found[update][name] for name in ('action', 'status', 'creator_uid')] == ['update', 'pending', anna]
    assert (found[update]['payload'], found[update]['refuge_snapshot']['id']) == ({'places': 6}, cim)
    assert (found[delete]['payload'], found[delete]['comment']) == (None, 'Ja no existeix')
    assert (found[rejected]['rejection_reason'], found[rejected]['reviewer_uid']) == (
        'Dada incorrecta', seed_uid('admin'))
    assert create not in found
    assert {create, update} <= set(mine(seeded('anna'))) and delete not in mine(seeded('anna'))
    assert {delete, rejected} <= set(mine(seeded('biel')))
    assert mine(seeded('biel'))[rejected]['creator_uid'] == biel


def test_cicle_complet_crear_canviar_i_buidar(author, admin, anonymous):
    today, tag = get_madrid_today().isoformat(), secrets.token_hex(6)
    links = [f'https://seed.invalid/{tag}/b', f'http://seed.invalid/{tag}/à?q=1#x']
    payload = new_payload(
        altitude='1800', places=12, type='orri', condition=2, region='Seed Aran', departement='', links=links,
        description='Teulada nova 🏔\nsegona línia', info_comp={'cheminee': 1, 'eau': 0})
    created = propose(author, 'create', payload=payload, comment='Trobat d’excursió')
    assert created == {
        'id': created['id'], 'refuge_id': None, 'refuge_snapshot': None, 'action': 'create',
        'payload': {**payload, 'altitude': 1800}, 'comment': 'Trobat d’excursió', 'status': 'pending',
        'creator_uid': author.uid, 'created_at': created['created_at'], 'reviewer_uid': None, 'reviewed_at': None,
        'rejection_reason': None, 'fields_to_check': []}
    assert datetime.fromisoformat(created['created_at']).utcoffset() in (timedelta(hours=1), timedelta(hours=2))
    assert mine(author, status='pending')[created['id']] == created

    approve(admin, created)
    approved = mine(author, status='approved')[created['id']]
    refuge = approved['refuge_id']
    assert approved == {**created, 'status': 'approved', 'refuge_id': refuge, 'reviewer_uid': None,
                        'reviewed_at': approved['reviewed_at']}
    assert datetime.fromisoformat(approved['reviewed_at']) > datetime.fromisoformat(created['created_at'])
    before = detail(anonymous, refuge)
    assert before == {
        'id': refuge, 'name': payload['name'], 'coord': pytest.approx(payload['coord']), 'altitude': 1800, 'places': 12,
        'info_comp': {**dict.fromkeys(AMENITIES, 0), 'cheminee': 1}, 'description': payload['description'],
        'links': links, 'type': 'orri', 'modified_at': today, 'region': 'Seed Aran', 'departement': None,
        'condition': 2}
    for verdict in ('approve', 'reject'):
        response = review(admin, created, verdict)
        assert (response.status_code, response.json()) == (409, {'error': 'Proposal is already approved'})

    partial = propose(author, 'update', refuge_id=refuge, payload={'places': 33})
    assert (partial['refuge_id'], partial['refuge_snapshot'], partial['payload'], partial['comment']) == (
        refuge, before, {'places': 33}, None)
    assert detail(anonymous, refuge) == before
    approve(admin, partial)
    assert detail(anonymous, refuge) == {**before, 'places': 33}

    moved = {'lat': payload['coord']['lat'] - 0.5, 'long': payload['coord']['long']}
    approve(admin, propose(author, 'update', refuge_id=refuge, payload={
        'name': f"{payload['name']} bis", 'coord': moved, 'altitude': None, 'places': None, 'description': None,
        'region': '', 'condition': None, 'type': 'fermée', 'links': links[1:], 'info_comp': {'poele': 1}}))
    assert detail(anonymous, refuge) == {
        **before, 'name': f"{payload['name']} bis", 'coord': pytest.approx(moved), 'altitude': None, 'places': None,
        'description': '', 'region': None, 'type': 'fermée', 'links': links[1:],
        'info_comp': {**dict.fromkeys(AMENITIES, 0), 'poele': 1}}
    assert mine(author)[partial['id']]['refuge_snapshot'] == before


def edited(refuge, **changes):
    return {'info_comp': {**refuge['info_comp'], **changes}}


def test_aprovar_una_proposta_antiga_no_desfa_els_serveis_que_n_ha_canviat_una_altra(
        author, make_user, admin, anonymous, make_refuge):
    refuge = make_refuge(info_comp={'lits': 1, 'poele': 1})
    before = detail(anonymous, refuge)
    marta = propose(author, 'update', refuge_id=refuge, payload=edited(before, bois=1))
    other = propose(make_user(), 'update', refuge_id=refuge, payload=edited(before, eau=1, poele=0))
    assert (marta['payload']['info_comp']['eau'], marta['payload']['info_comp']['poele']) == (0, 1)

    approve(admin, other)
    assert detail(anonymous, refuge) == {**before, **edited(before, eau=1, poele=0)}
    approve(admin, marta)
    assert detail(anonymous, refuge) == {**before, **edited(before, eau=1, poele=0, bois=1)}

    approve(admin, propose(author, 'update', refuge_id=refuge, payload=edited(detail(anonymous, refuge), eau=0)))
    assert detail(anonymous, refuge) == {**before, **edited(before, poele=0, bois=1)}


def test_aprovar_una_proposta_antiga_no_desfa_els_enllacos_que_n_ha_canviat_una_altra(
        author, make_user, admin, anonymous, make_refuge):
    first, second, mine_, theirs = (f'https://seed.invalid/{secrets.token_hex(8)}' for _ in range(4))
    refuge = make_refuge(links=[first, second])
    before = detail(anonymous, refuge)
    old = propose(author, 'update', refuge_id=refuge, payload={'links': [first, second, mine_]})
    new = propose(make_user(), 'update', refuge_id=refuge, payload={'links': [first, theirs]})
    approve(admin, new)
    assert detail(anonymous, refuge) == {**before, 'links': [first, theirs]}
    approve(admin, old)
    assert detail(anonymous, refuge) == {**before, 'links': [first, mine_, theirs]}


def test_rebutjar_no_toca_el_refugi(author, admin, anonymous, shared_refuge):
    before = detail(anonymous, shared_refuge)
    with_reason, without = (
        propose(author, 'update', refuge_id=shared_refuge, payload={'places': places}) for places in (1, 2))
    response = review(admin, with_reason, 'reject', {'reason': 'x' * 2001})
    assert (response.status_code, set(response.json()['details'])) == (400, {'reason'})
    for reason in (None, 3 * ['x'], 'a\x00b'):
        assert review(admin, with_reason, 'reject', {'reason': reason}).status_code == 400
    assert mine(author)[with_reason['id']]['status'] == 'pending'

    response = review(admin, with_reason, 'reject', {'reason': 'ñ' * 2000})
    assert (response.status_code, response.json()) == (200, {'message': 'Proposal rejected successfully'})
    assert review(admin, without, 'reject').status_code == 200
    rejected = mine(author, status='rejected')
    assert rejected[with_reason['id']] == {
        **with_reason, 'status': 'rejected', 'reviewer_uid': None, 'rejection_reason': 'ñ' * 2000,
        'reviewed_at': rejected[with_reason['id']]['reviewed_at']}
    assert rejected[without['id']]['rejection_reason'] is None
    for verdict in ('approve', 'reject'):
        response = review(admin, without, verdict)
        assert (response.status_code, response.json()) == (409, {'error': 'Proposal is already rejected'})
    assert detail(anonymous, shared_refuge) == before


def test_esborrar_un_refugi_s_emporta_tot_el_que_en_penja(make_user, author, admin, anonymous, upload, make_refuge):
    refuge, other, start = make_refuge(), make_user(), get_madrid_today() + timedelta(days=5)
    photo = upload(other, 'refuge', refuge_id=refuge).json()['uploaded'][0]
    renovation = other.post('/renovations/', {
        'refuge_id': refuge, 'ini_date': start.isoformat(), 'fin_date': start.isoformat(), 'description': 'Teulada',
        'group_link': 'https://seed.invalid/grup'}).json()['id']
    assert other.post(f'/refuges/{refuge}/visits/{start.isoformat()}/', {'num_visitors': 1}).status_code == 201
    assert other.post(f'/users/{other.uid}/favorite-refuges/', {'refuge_id': refuge}).status_code == 200
    pending = propose(other, 'update', refuge_id=refuge, payload={'places': 7}, comment='Hi caben més')
    delete = propose(author, 'delete', refuge_id=refuge, comment='Destruït per una allau')
    assert (delete['payload'], delete['refuge_snapshot']['id']) == (None, refuge)

    approve(admin, delete)
    assert anonymous.get(f'/refuges/{refuge}/').status_code == 404
    assert other.get(f'/refuges/{refuge}/media/').status_code == 404
    assert other.get(f'/refuges/{refuge}/visits/').status_code == 404
    assert other.get(f'/renovations/{renovation}/').status_code == 404
    assert requests.get(photo['url'], timeout=60).status_code == 404
    profile = other.get(f'/users/{other.uid}/').json()
    assert (profile['favourite_refuges'], profile['uploaded_photos_keys'], profile['num_renovated_refuges']) == (
        [], [], 0)

    done, dropped = mine(author)[delete['id']], mine(other)[pending['id']]
    assert done == {**delete, 'status': 'approved', 'refuge_id': None, 'reviewer_uid': None,
                    'reviewed_at': done['reviewed_at']}
    assert dropped == {**pending, 'status': 'rejected', 'refuge_id': None, 'reviewed_at': dropped['reviewed_at'],
                       'rejection_reason': 'refuge has been deleted'}
    response = review(admin, pending, 'approve')
    assert (response.status_code, response.json()) == (409, {'error': 'Proposal is already rejected'})
    response = send(author, 'delete', refuge_id=refuge)
    assert (response.status_code, response.json()) == (400, {'error': 'Refuge does not exists'})


def test_cancel_lar_una_de_pendent_de_cada_tipus(author, make_user, admin, anonymous, shared_refuge):
    before, other = detail(anonymous, shared_refuge), make_user()
    for proposal in (propose(author, 'create', payload=new_payload()),
                     propose(author, 'update', refuge_id=shared_refuge, payload={'places': 9}),
                     propose(author, 'delete', refuge_id=shared_refuge)):
        url = f"{URL}{proposal['id']}/"
        for stranger in (other, admin):
            for response in (stranger.post(f'{url}cancel/'), stranger.delete(url)):
                assert (response.status_code, response.json()) == (404, NOT_FOUND)
        response = author.delete(url)
        assert (response.status_code, response.json()['code']) == (409, 'proposal_pending')
        assert mine(author)[proposal['id']] == proposal

        response = author.post(f'{url}cancel/')
        assert (response.status_code, response.content) == (204, b'')
        assert proposal['id'] not in mine(author)
        assert author.post(f'{url}cancel/').status_code == 404
        for verdict in ('approve', 'reject'):
            response = review(admin, proposal, verdict)
            assert (response.status_code, response.json()) == (404, NOT_FOUND)
    assert detail(anonymous, shared_refuge) == before


def test_una_de_rebutjada_es_treu_de_la_llista_i_una_d_aprovada_no(author, admin, anonymous, make_refuge):
    refuge = make_refuge()
    approved, rejected = (propose(author, 'update', refuge_id=refuge, payload={'places': places}, comment='Meu')
                          for places in (31, 32))
    approve(admin, approved)
    assert review(admin, rejected, 'reject', {'reason': 'No es pot comprovar.'}).status_code == 200
    url, listed = f"{URL}{approved['id']}/", mine(author)[approved['id']]
    for response in (author.post(f'{url}cancel/'), author.delete(url)):
        assert (response.status_code, response.json()) == (409, {'error': 'Proposal is already approved'})
    assert mine(author)[approved['id']] == listed

    url = f"{URL}{rejected['id']}/"
    assert author.post(f'{url}cancel/').status_code == 409
    response = author.delete(url)
    assert (response.status_code, response.content) == (204, b'')
    assert author.delete(url).status_code == 404
    assert rejected['id'] not in mine(author)
    kept = of_refuge(admin, refuge)[rejected['id']]
    assert (kept['creator_uid'], kept['comment'], kept['payload']) == ('unknown', None, rejected['payload'])
    assert detail(anonymous, refuge)['places'] == 31


def test_possibles_duplicats(author, anonymous, make_refuge):
    refuge = make_refuge()
    existing = detail(anonymous, refuge)
    name, lat, long = existing['name'], existing['coord']['lat'], existing['coord']['long']

    def at(lat_offset, wanted=name):
        return send(author, 'create', payload={'name': wanted, 'coord': {'lat': lat + lat_offset, 'long': long}})

    for wanted in (name, name.upper(), f'Refugi {name}'):
        response = at(0, wanted)
        assert response.status_code == 409
        assert response.json() == {
            'error': 'possible_duplicates', 'code': 'possible_duplicates', 'message': DUPLICATES,
            'possible_duplicates': [{'id': refuge, 'name': name, 'distance_m': 0}]}
    near = at(0.004)
    assert near.status_code == 409
    assert 430 <= near.json()['possible_duplicates'][0]['distance_m'] <= 450
    assert at(0.005).status_code == 201
    assert at(0, 'Zzqx vjk').status_code == 201
    assert at(0.005).status_code == 201


def test_un_enllac_nomes_pot_ser_d_un_refugi(author, admin, anonymous, make_refuge):
    link = f'https://seed.invalid/{secrets.token_hex(8)}'
    owner, other = make_refuge(links=[link]), make_refuge()
    before = detail(anonymous, other)
    update = propose(author, 'update', refuge_id=other, payload={'places': 5, 'links': [f'{link}/nou', link]})
    create = propose(author, 'create', payload=new_payload(links=[link]))
    for proposal in (update, create):
        response = review(admin, proposal, 'approve')
        assert response.status_code == 409
        assert response.json() == {'error': LINK_USED, 'code': 'link_already_used', 'message': LINK_USED}
        assert mine(author)[proposal['id']]['status'] == 'pending'
    assert detail(anonymous, other) == before
    assert detail(anonymous, owner)['links'] == [link]

    approve(admin, propose(author, 'update', refuge_id=owner, payload={'links': []}))
    approve(admin, update)
    assert detail(anonymous, other) == {**before, 'places': 5, 'links': [f'{link}/nou', link]}
    assert review(admin, create, 'reject').status_code == 200


def test_llistar_i_filtrar(author, make_user, admin, shared_refuge):
    other = make_user()
    old = propose(author, 'update', refuge_id=shared_refuge, payload={'places': 1})
    new = propose(other, 'delete', refuge_id=shared_refuge)
    assert review(admin, new, 'reject', {'reason': ''}).status_code == 200

    everything = of_refuge(admin, shared_refuge)
    assert everything[new['id']]['rejection_reason'] is None
    assert list(everything).index(new['id']) < list(everything).index(old['id'])
    assert {proposal['refuge_id'] for proposal in everything.values()} == {shared_refuge}
    pending, rejected = (of_refuge(admin, shared_refuge, status=status) for status in ('pending', 'rejected'))
    assert old['id'] in pending and new['id'] not in pending
    assert new['id'] in rejected and old['id'] not in rejected
    approved = of_refuge(admin, shared_refuge, status='approved').values()
    assert [proposal['action'] for proposal in approved] == ['create']
    assert old['id'] in {proposal['id'] for proposal in admin.get(URL, params={'status': 'pending'}).json()}
    for refuge in (UNKNOWN, 'no-es-un-uuid'):
        assert of_refuge(admin, refuge) == {}

    assert set(mine(other)) == {new['id']}
    assert new['id'] not in mine(author) and new['id'] not in mine(admin)
    for client, path in ((admin, URL), (author, MINE)):
        for status in ('oberta', 'PENDING'):
            response = client.get(path, params={'status': status})
            assert response.status_code == 400
            assert response.json() == {'error': f'Invalid status filter: {status}. '
                                                "Must be 'to_check', 'pending', 'approved', or 'rejected'"}
        assert client.get(path, params={'status': ''}).status_code == 200


@pytest.mark.parametrize('body, field', [
    ({}, 'action'), ({'action': 'x'}, 'action'), ({'action': None}, 'action'),
    ({'action': 'create'}, 'payload'), ({'action': 'create', 'payload': {}}, 'payload'),
    ({'action': 'create', 'payload': 'text'}, 'payload'), ({'action': 'create', 'payload': [1]}, 'payload'),
    ({'action': 'create', 'payload': {'coord': {'lat': 1, 'long': 1}}}, 'payload'),
    ({'action': 'create', 'payload': {'name': 'Sense lloc'}}, 'payload'),
    ({'action': 'create', 'refuge_id': UNKNOWN, 'payload': new_payload()}, 'refuge_id'),
    ({'action': 'create', 'payload': new_payload(), 'comment': 'x' * 4001}, 'comment'),
    ({'action': 'update', 'payload': {'places': 1}}, 'refuge_id'),
    ({'action': 'update', 'refuge_id': '', 'payload': {'places': 1}}, 'refuge_id'),
    ({'action': 'update', 'refuge_id': UNKNOWN}, 'payload'),
    ({'action': 'update', 'refuge_id': UNKNOWN, 'payload': {}}, 'payload'),
    ({'action': 'delete'}, 'refuge_id'),
    ({'action': 'delete', 'refuge_id': UNKNOWN, 'payload': {'places': 1}}, 'payload'),
])
def test_validacio_per_accio(author, body, field):
    response = author.post(URL, body)
    assert response.status_code == 400
    assert response.json()['error'] == 'Invalid data'
    assert set(response.json()['details']) == {field}


@pytest.mark.parametrize('fields', [
    {'name': ''}, {'name': '   '}, {'name': None}, {'name': 7}, {'name': 'x' * 256}, {'name': 'a\x00b'},
    {'coord': None}, {'coord': [1, 2]}, {'coord': {'lat': 1}}, {'coord': {'lat': 0, 'long': 0}},
    {'coord': {'lat': 90.1, 'long': 0}}, {'coord': {'lat': 0, 'long': -180.1}}, {'coord': {'lat': 'nan', 'long': 1}},
    {'altitude': -1}, {'altitude': 8849}, {'altitude': 'alt'}, {'places': -1}, {'places': 2 ** 31}, {'places': 1.5},
    {'condition': 4}, {'condition': -1}, {'type': 'hotel'}, {'type': None}, {'region': 'x' * 256},
    {'departement': 'x' * 256}, {'info_comp': {'cheminee': 2}}, {'info_comp': {'wifi': 1}}, {'info_comp': [1]},
    {'links': 'https://seed.invalid'}, {'links': None}, {'links': ['no-es-url']}, {'links': ['ftp://seed.invalid/x']},
    {'links': ['javascript:alert(1)']}, {'links': ['https://seed.invalid/x', 'https://seed.invalid/x']},
    {'links': ['https://seed.invalid/' + 'x' * 2028]}, {'description': 'à' * 10_001},
    {'id': UNKNOWN}, {'visitors': ['x']}, {'images_metadata': []}, {'modified_at': '2020-01-01'}, {'remarque': 'x'},
], ids=lambda fields: ascii(fields)[:45])
def test_validacio_del_payload(author, fields):
    response = send(author, 'create', payload=new_payload(**fields))
    assert response.status_code == 400
    assert response.json()['error'] == 'Invalid data'
    assert set(response.json()['details']) == {'payload'}


def test_limits_acceptats(author, admin, anonymous):
    token = secrets.token_hex(8)
    link = f'https://seed.invalid/{token}/'
    payload = new_payload(
        name=seed_name(token).ljust(255, 'ñ'), altitude=8848, places=2 ** 31 - 1, region='x' * 255, condition=0,
        departement='à' * 255, links=[link.ljust(2048, 'x')], description='à' * 10_000)
    proposal = propose(author, 'create', payload=payload, comment='é' * 4000)
    approve(admin, proposal)
    refuge = detail(anonymous, mine(author)[proposal['id']]['refuge_id'])
    assert {name: refuge[name] for name in payload if name != 'coord'} == {
        name: value for name, value in payload.items() if name != 'coord'}


def test_cossos_que_no_son_un_json_valid(author):
    headers = {'Content-Type': 'application/json'}
    for raw in ('no es json', '[1]', 'null', '"x"', '{"action":"create","payload":{"name":"x","coord":{"lat":NaN}}}'):
        assert author.post(URL, data=raw, headers=headers).status_code == 400, raw
    assert author.post(URL, data={'action': 'create'}).status_code == 415
    assert author.patch(URL, {}).status_code == 405


def test_refugi_o_proposta_inexistents(author, admin):
    for refuge in (UNKNOWN, 'no-es-un-uuid', 'Xk29fjQ0aZ'):
        for response in (send(author, 'update', refuge_id=refuge, payload={'places': 1}),
                         send(author, 'delete', refuge_id=refuge)):
            assert (response.status_code, response.json()) == (400, {'error': 'Refuge does not exists'})
    for proposal in (UNKNOWN, 'no-es-un-uuid', '%00'):
        for verdict in ('approve', 'reject'):
            response = review(admin, {'id': proposal}, verdict)
            assert (response.status_code, response.json()) == (404, NOT_FOUND)
    assert admin.get(f'{URL}{UNKNOWN}/approve/').status_code == 405


def test_permisos(author, admin, anonymous, seeded, login, shared_refuge):
    proposal = propose(author, 'update', refuge_id=shared_refuge, payload={'places': 3})
    body = {'action': 'update', 'refuge_id': shared_refuge, 'payload': {'places': 4}}
    for response in (anonymous.get(URL), anonymous.get(MINE), anonymous.post(URL, body),
                     review(anonymous, proposal, 'approve'), review(anonymous, proposal, 'reject'),
                     anonymous.post(f"{URL}{proposal['id']}/cancel/"), anonymous.delete(f"{URL}{proposal['id']}/")):
        assert response.status_code == 401
    stranger = login(seed_uid('sense-perfil'))
    for response in (stranger.get(URL), stranger.get(MINE), stranger.post(URL, body),
                     review(stranger, proposal, 'approve')):
        assert (response.status_code, response.json()['code']) == (403, 'profile_required')
    for response in (author.get(URL), review(author, proposal, 'approve'), review(author, proposal, 'reject'),
                     review(author, {'id': UNKNOWN}, 'approve')):
        assert response.status_code == 403
    for who, code in (('sense-edat', 'age_not_confirmed'), ('bloquejat', 'user_blocked')):
        for payload in (body, {}):
            response = seeded(who).post(URL, payload)
            assert (response.status_code, response.json()['code']) == (403, code)
        assert mine(seeded(who)) == {}
    assert mine(author)[proposal['id']] == proposal
    assert review(admin, proposal, 'reject').status_code == 200


def test_un_admin_pot_aprovar_la_seva(admin, anonymous, make_refuge):
    refuge = make_refuge()
    proposal = propose(admin, 'update', refuge_id=refuge, payload={'places': 21})
    assert proposal['id'] in mine(admin)
    approve(admin, proposal)
    assert detail(anonymous, refuge)['places'] == 21


def test_qui_s_esborra_el_compte_deixa_la_proposta_sense_nom_ni_comentari(make_user, admin, shared_refuge):
    leaver = make_user()
    proposal = propose(leaver, 'update', refuge_id=shared_refuge, payload={'places': 9}, comment='Soc la Maria')
    assert leaver.delete(f'/users/{leaver.uid}/').status_code == 204
    assert of_refuge(admin, shared_refuge)[proposal['id']] == {**proposal, 'creator_uid': 'unknown', 'comment': None}
    assert review(admin, proposal, 'reject').status_code == 200


def test_el_limit_dels_enllacos_es_en_bytes(author):
    path = ''.join(chr(0x4E00 + secrets.randbelow(20_000)) for _ in range(2000))
    assert send(author, 'create', payload=new_payload(links=[f'https://seed.invalid/{path}'])).status_code == 400


def test_un_refugi_amb_el_maxim_de_text_encara_admet_propostes(author, admin, make_refuge):
    token = secrets.token_hex(8)
    refuge = make_refuge(description='x' * 20_000)
    links = [f'https://seed.invalid/{token}/{number}'.ljust(2048, 'x') for number in range(10)]
    approve(admin, propose(author, 'update', refuge_id=refuge, payload={'links': links}))
    response = send(author, 'delete', refuge_id=refuge)
    assert response.status_code == 201, response.text


def confirm(client, proposal, body=None, **headers):
    return client.post(f"{URL}{proposal['id']}/confirm/", body or {}, **headers)


def test_una_proposta_feta_sense_connexio_es_completa_i_l_autor_la_confirma_un_sol_cop(
        author, admin, anonymous, make_refuge, make_user):
    near = detail(anonymous, make_refuge(region='Seed Benasque', departement='Seed Aragó'))['coord']
    payload = new_payload(coord={'lat': near['lat'] + 0.01, 'long': near['long']}, places=4)
    sent = propose(author, 'create', payload=payload, complete_missing=True)
    assert sent['status'] == 'to_check' and sent['fields_to_check'] == ['region', 'departement', 'altitude']
    filled = sent['payload']
    assert {**filled, 'altitude': None} == {
        **payload, 'region': 'Seed Benasque', 'departement': 'Seed Aragó', 'altitude': None}
    assert mine(author)[sent['id']] == sent
    assert sent['id'] not in {p['id'] for p in admin.get(URL).json()}
    for verdict in ('approve', 'reject'):
        assert review(admin, sent, verdict).status_code == 404

    assert confirm(make_user(), sent).status_code == confirm(admin, sent).status_code == 404
    assert confirm(anonymous, sent).status_code == 401
    for bad in ({'altitude': 1900}, {'payload': {'name': ''}}, {'payload': {'status': 'approved'}}):
        assert confirm(author, sent, bad).status_code == 400
    changes = {'name': f"{payload['name']} bis", 'places': 7, 'region': 'Seed Sahún', 'altitude': 1900}
    response = confirm(author, sent, {'payload': changes, 'comment': 'Revisada'})
    assert response.status_code == 200, response.text
    confirmed = response.json()
    assert confirmed == {**sent, 'status': 'pending', 'comment': 'Revisada', 'payload': {**filled, **changes}}
    again = confirm(author, sent, {'payload': {'altitude': 1}})
    assert (again.status_code, again.json()['code']) == (409, 'proposal_already_confirmed')
    assert mine(author)[sent['id']] == confirmed

    assert sent['id'] in {p['id'] for p in admin.get(URL, params={'status': 'pending'}).json()}
    approve(admin, sent)
    refuge = detail(anonymous, mine(author)[sent['id']]['refuge_id'])
    assert {**refuge, **changes, 'departement': 'Seed Aragó'} == refuge


def test_una_proposta_completa_o_sense_la_marca_no_s_ha_de_revisar(author):
    complete = {'region': 'Seed A', 'departement': 'Seed B', 'altitude': 1000}
    assert propose(author, 'create', payload=new_payload(**complete), complete_missing=True)['status'] == 'pending'
    assert propose(author, 'create', payload=new_payload())['status'] == 'pending'
    assert send(author, 'create', payload=new_payload(), complete_missing='potser').status_code == 400
