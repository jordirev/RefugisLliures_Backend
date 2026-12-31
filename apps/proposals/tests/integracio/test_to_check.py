from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.db import connections, transaction
from django.utils import timezone

from apps.core.rls import rls_context
from apps.core.tests.concurrency import start_blocked
from apps.proposals.tests.helpers import (
    MINE, PROPOSALS, admin_claims, api_delete, api_get, api_post, approve_url, cancel_url, count_proposals,
    create_body, detail_url, make_proposal, make_refuge, make_user, new_payload, new_refuge_id, proposal_row, refuge_state, reject_url, sql, update_body,
    user_claims)
from apps.proposals.tests.integracio.test_concurrency import commit_world  # noqa: F401
from apps.proposals.tests.integracio.test_duplicates import LAT, LONG, north
from apps.refuges.elevation import ElevationUnavailable

ELEVATION = 'apps.proposals.services.elevation.get_elevation'
HERE = {'lat': LAT, 'long': LONG}
THERE = {'lat': LAT + 0.02, 'long': LONG}
FILLED = {'region': 'Benasque', 'departement': 'Aragón', 'altitude': 1855}

http = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
        pytest.mark.real_permissions]
threads = [pytest.mark.db_infra, pytest.mark.integration, pytest.mark.slow, pytest.mark.real_permissions]


def confirm_url(proposal_id):
    return f'{PROPOSALS}{proposal_id}/confirm/'


@pytest.fixture
def get_elevation():
    with patch(ELEVATION, return_value=1855) as mock:
        yield mock


@pytest.fixture
def notify():
    with patch('apps.proposals.services.notify') as mock:
        yield mock


@pytest.fixture
def valley(get_elevation, notify):
    for uid in ('u1', 'u2', 'adm'):
        make_user(uid)
    make_refuge(name='Lluny', **{'lat': LAT + 1, 'long': LONG}, region='Lluny', departement='Lluny')
    return make_refuge(name='Veí', lat=north(3000)['lat'], long=LONG, region='Benasque', departement='Aragón')


def offline_body(**payload):
    body = create_body(name='Cabana Nova', coord=HERE, altitude=None, **payload)
    return {**body, 'complete_missing': True}


def send(client, body, uid='u1', **headers):
    return api_post(client, PROPOSALS, user_claims(uid), body, **headers)


def to_check(client, **payload):
    response = send(client, offline_body(**payload))
    assert response.status_code == 201 and response.json()['status'] == 'to_check', response.content
    return response.json()['id']


def confirm(client, proposal_id, body=None, uid='u1'):
    return api_post(client, confirm_url(proposal_id), user_claims(uid), body or {})


@pytest.mark.usefixtures('valley')
class TestCompletar:
    pytestmark = http

    def test_omple_el_que_falta_i_queda_per_revisar(self, client, notify):
        response = send(client, offline_body())
        assert response.status_code == 201
        data = response.json()
        assert data['status'] == 'to_check'
        assert data['payload'] == {**new_payload(name='Cabana Nova', coord=HERE), **FILLED}
        assert proposal_row(data['id'])['payload'] == data['payload']
        assert data['fields_to_check'] == ['region', 'departement', 'altitude']
        event, uids, path = notify.call_args.args
        assert (event.name, uids, path) == ('PROPOSAL_TO_CHECK', ['u1'], f"proposta/{data['id']}")
        assert notify.call_args.kwargs == {'refuge_name': 'Cabana Nova'}

    def test_no_trepitja_el_que_ha_escrit_l_usuari(self, client, get_elevation):
        body = offline_body(region='Meu', departement='Meva')
        body['payload']['altitude'] = 0
        response = send(client, body).json()
        assert response['status'] == 'pending'
        assert response['payload'] == body['payload']
        get_elevation.assert_not_called()

    def test_altitud_escrita_i_lloc_en_blanc(self, client, get_elevation):
        body = offline_body(region='', departement=None)
        body['payload']['altitude'] = 1200
        response = send(client, body).json()
        payload = response['payload']
        assert (payload['region'], payload['departement'], payload['altitude']) == ('Benasque', 'Aragón', 1200)
        assert response['fields_to_check'] == ['region', 'departement']
        get_elevation.assert_not_called()

    @pytest.mark.parametrize('typed, expected', [
        ({'region': 'benasque '}, ('benasque', 'Aragón')),
        ({'departement': 'Catalunya'}, (None, 'Catalunya')),
        ({'region': 'Vielha'}, ('Vielha', None)),
    ])
    def test_a_la_frontera_no_barreja_el_vei_amb_el_que_s_ha_escrit(self, client, typed, expected):
        response = send(client, offline_body(**typed)).json()
        payload = response['payload']
        assert (payload.get('region'), payload.get('departement')) == expected
        assert response['status'] == 'to_check'

    def test_un_vei_just_dins_dels_cinc_quilometres_hi_compta(self, client):
        sql("UPDATE refuges.refuges SET coord = ST_GeogFromText(%s) WHERE name = 'Veí'",
            [f"SRID=4326;POINT({LONG} {north(4900)['lat']})"])
        assert send(client, offline_body()).json()['payload']['region'] == 'Benasque'

    def test_a_nivell_del_mar_l_altitud_es_zero(self, client, get_elevation):
        get_elevation.return_value = 0
        assert send(client, offline_body()).json()['payload']['altitude'] == 0

    def test_sense_cap_vei_a_cinc_quilometres_el_lloc_queda_buit(self, client):
        sql("UPDATE refuges.refuges SET coord = ST_GeogFromText(%s) WHERE name = 'Veí'",
            [f"SRID=4326;POINT({LONG} {north(5100)['lat']})"])
        response = send(client, offline_body()).json()
        assert response['status'] == 'to_check' and response['payload']['altitude'] == 1855
        assert response['fields_to_check'] == ['region', 'departement', 'altitude']
        assert not {'region', 'departement'} & set(response['payload'])

    def test_tria_el_vei_mes_proper_que_digui_on_es(self, client):
        make_refuge(name='Buit', lat=north(1000)['lat'], long=LONG)
        make_refuge(name='Mig', lat=north(2000)['lat'], long=LONG, region='Sahún', departement='')
        payload = send(client, offline_body()).json()['payload']
        assert payload['region'] == 'Sahún' and not payload.get('departement')

    @pytest.mark.parametrize('behaviour', [
        {'side_effect': ElevationUnavailable('x')}, {'return_value': None}, {'return_value': -3},
        {'return_value': 9000}])
    def test_sense_altitud_la_proposta_no_es_perd(self, client, get_elevation, behaviour):
        get_elevation.configure_mock(**behaviour)
        response = send(client, offline_body())
        assert response.status_code == 201 and response.json()['status'] == 'to_check'
        assert response.json()['payload']['altitude'] is None

    def test_sense_la_marca_tot_continua_igual(self, client, get_elevation, notify):
        body = offline_body()
        del body['complete_missing']
        response = send(client, body).json()
        assert response['status'] == 'pending' and response['payload'] == body['payload']
        assert response['fields_to_check'] == []
        get_elevation.assert_not_called()
        notify.assert_not_called()

    def test_una_correccio_mai_es_completa(self, client, valley, notify):
        response = send(client, {**update_body(valley, {'places': 3}), 'complete_missing': True}).json()
        assert response['status'] == 'pending' and response['payload'] == {'places': 3}
        notify.assert_not_called()

    def test_un_duplicat_no_es_desa_ni_consulta_l_altitud(self, client, get_elevation, notify):
        make_refuge(name='Cabana Nova', lat=LAT, long=LONG)
        assert send(client, offline_body()).status_code == 409
        assert count_proposals() == 0
        get_elevation.assert_not_called()
        notify.assert_not_called()

    def test_un_reintent_no_duplica_ni_la_proposta_ni_l_avis(self, client, notify, get_elevation):
        first = send(client, offline_body(), HTTP_IDEMPOTENCY_KEY='k1')
        again = send(client, offline_body(), HTTP_IDEMPOTENCY_KEY='k1')
        assert again.status_code == 201 and again.json() == first.json()
        assert count_proposals() == 1
        assert notify.call_count == get_elevation.call_count == 1

    def test_marca_no_booleana_400(self, client):
        assert send(client, {**offline_body(), 'complete_missing': 'potser'}).status_code == 400


@pytest.mark.usefixtures('valley')
class TestConfirmar:
    pytestmark = http

    def test_acceptar_sense_canvis_la_passa_a_moderacio(self, client):
        pid = to_check(client)
        before = proposal_row(pid)
        response = confirm(client, pid)
        assert response.status_code == 200 and response.json()['status'] == 'pending'
        assert proposal_row(pid) == {**before, 'status': 'pending'}

    def test_acceptar_amb_canvis_nomes_toca_aquests_camps(self, client):
        pid = to_check(client)
        before = proposal_row(pid)
        response = confirm(client, pid, {'payload': {'region': 'Sahún', 'altitude': 1900}})
        assert response.status_code == 200
        assert response.json()['payload'] == {**before['payload'], 'region': 'Sahún', 'altitude': 1900}
        assert proposal_row(pid)['payload'] == response.json()['payload']

    def test_es_poden_canviar_tots_els_camps_i_s_aproven(self, client):
        pid = to_check(client)
        changes = {**new_payload(name='Cabana Vella', coord=north(4000)), 'altitude': 1900, 'region': 'Sahún',
                   'departement': 'Osca', 'places': 7, 'condition': 2, 'description': 'Al costat del riu',
                   'links': ['https://exemple.cat/cabana'], 'info_comp': {'bois': 1, 'eau': 0}}
        response = confirm(client, pid, {'payload': changes, 'comment': 'Ara sí'})
        assert response.status_code == 200, response.content
        assert proposal_row(pid)['payload'] == response.json()['payload'] == changes
        assert proposal_row(pid)['comment'] == response.json()['comment'] == 'Ara sí'
        assert api_post(client, approve_url(pid), admin_claims('adm')).status_code == 200
        state = refuge_state(new_refuge_id(pid))
        assert (state['name'], state['altitude'], state['places']) == ('Cabana Vella', 1900, 7)

    def test_el_comentari_es_pot_treure_i_si_no_s_envia_es_queda(self, client):
        keep, drop = (send(client, {**offline_body(), 'comment': 'Hi vaig dormir'}).json()['id'] for _ in range(2))
        assert confirm(client, keep).json()['comment'] == 'Hi vaig dormir'
        assert confirm(client, drop, {'comment': None}).json()['comment'] is None

    @pytest.mark.parametrize('changes', [{'name': 'Refugi Vell'}, {'coord': THERE}])
    def test_si_el_canvi_la_fa_igual_que_un_refugi_que_ja_hi_es_409(self, client, changes):
        make_refuge(name='Refugi Vell', lat=LAT, long=LONG)
        make_refuge(name='Cabana Nova', **THERE)
        pid = to_check(client)
        response = confirm(client, pid, {'payload': changes})
        assert response.status_code == 409 and response.json()['code'] == 'possible_duplicates'
        assert len(response.json()['possible_duplicates']) == 1
        assert proposal_row(pid)['status'] == 'to_check'

    def test_sense_canviar_ni_el_nom_ni_el_punt_no_es_tornen_a_buscar_duplicats(self, client):
        pid = to_check(client)
        make_refuge(name='Cabana Nova', lat=LAT, long=LONG)
        assert confirm(client, pid, {'payload': {'name': 'Cabana Nova', 'altitude': 1}}).status_code == 200

    def test_es_pot_buidar_un_camp_i_s_aprova(self, client):
        pid = to_check(client)
        assert confirm(client, pid, {'payload': {'altitude': None, 'region': ''}}).status_code == 200
        assert api_post(client, approve_url(pid), admin_claims('adm')).status_code == 200
        state = refuge_state(new_refuge_id(pid))
        assert (state['altitude'], state['region'], state['departement']) == (None, None, 'Aragón')

    def test_un_cop_acceptada_ja_no_es_pot_tocar(self, client):
        pid = to_check(client)
        confirm(client, pid)
        response = confirm(client, pid, {'payload': {'altitude': 1}})
        assert response.status_code == 409 and response.json()['code'] == 'proposal_already_confirmed'
        assert proposal_row(pid)['payload']['altitude'] == 1855

    def test_un_reintent_amb_la_mateixa_clau_torna_la_primera_resposta(self, client):
        pid = to_check(client)
        first, again = (api_post(client, confirm_url(pid), user_claims('u1'), {'payload': {'altitude': 1900}},
                                 HTTP_IDEMPOTENCY_KEY='c1') for _ in range(2))
        assert first.status_code == again.status_code == 200 and first.json() == again.json()

    @pytest.mark.parametrize('status', ['pending', 'approved', 'rejected'])
    def test_les_que_no_son_per_revisar_409(self, client, status):
        assert confirm(client, make_proposal(status=status)).status_code == 409

    @pytest.mark.parametrize('claims', [user_claims('u2'), admin_claims('adm')])
    def test_nomes_l_autor(self, client, claims):
        pid = to_check(client)
        assert api_post(client, confirm_url(pid), claims, {'payload': {'altitude': 1}}).status_code == 404
        assert proposal_row(pid)['status'] == 'to_check'

    @pytest.mark.parametrize('pid', ['0197b1c2-0000-7000-8000-000000000001', 'xyz'])
    def test_inexistent_404(self, client, pid):
        assert confirm(client, pid).status_code == 404

    def test_anonim_i_bloquejat(self, client):
        pid = to_check(client)
        assert client.post(confirm_url(pid)).status_code == 401
        sql("UPDATE users.users SET is_blocked = true, blocked_reason = 'strikes', blocked_at = now() WHERE uid = 'u1'")
        assert confirm(client, pid).status_code == 403

    def test_sense_edat_confirmada_403(self, client):
        pid = to_check(client)
        sql("UPDATE users.users SET age_confirmed_at = NULL, age_threshold = NULL WHERE uid = 'u1'")
        response = confirm(client, pid)
        assert (response.status_code, response.json()['code']) == (403, 'age_not_confirmed')
        assert proposal_row(pid)['status'] == 'to_check'

    @pytest.mark.parametrize('body', [
        *({'payload': payload} for payload in (
            {'altitude': -1}, {'altitude': 8849}, {'altitude': 'alt'}, {'region': 'x' * 256}, {'region': 3 * ['a']},
            {'name': ' '}, {'name': None}, {'coord': None}, {'coord': {'lat': 91, 'long': 0}}, {'type': 'castell'},
            {'info_comp': {'piscina': 1}}, {'links': ['ftp://a.b']}, {'condition': 4}, {'status': 'approved'},
            ['altitude'], None)),
        {'altitude': 1900}, {'action': 'delete'}, {'comment': 'x' * 4001}, ['payload']])
    def test_dades_no_valides_400(self, client, body):
        pid = to_check(client)
        assert confirm(client, pid, body).status_code == 400
        assert proposal_row(pid)['status'] == 'to_check'


@pytest.mark.usefixtures('valley')
class TestModeracio:
    pytestmark = http

    def test_l_autor_la_veu_i_els_moderadors_encara_no(self, client):
        pid = to_check(client)
        assert [(p['id'], p['status']) for p in api_get(client, MINE, user_claims('u1')).json()] == [(pid, 'to_check')]
        assert [p['id'] for p in api_get(client, f'{MINE}?status=to_check', user_claims('u1')).json()] == [pid]
        for query in ('', '?status=pending', '?status=to_check'):
            assert api_get(client, PROPOSALS + query, admin_claims('adm')).json() == []
        confirm(client, pid)
        assert [p['id'] for p in api_get(client, PROPOSALS, admin_claims('adm')).json()] == [pid]

    def test_no_es_pot_aprovar_ni_rebutjar(self, client):
        pid = to_check(client)
        for url in (approve_url(pid), reject_url(pid)):
            assert api_post(client, url, admin_claims('adm'), {}).status_code == 404
        assert proposal_row(pid)['status'] == 'to_check'

    def test_l_autor_la_pot_cancel_lar_pero_no_eliminar_com_si_fos_revisada(self, client):
        pid = to_check(client)
        assert api_post(client, cancel_url(pid), user_claims('u2'), {}).status_code == 404
        assert api_delete(client, detail_url(pid), user_claims('u1')).status_code == 409
        assert api_post(client, cancel_url(pid), user_claims('u1'), {}).status_code == 204
        assert count_proposals() == 0
        assert confirm(client, pid).status_code == 404


class TestNoRevisades:
    pytestmark = http

    def run(self):
        out = StringIO()
        call_command('release_unchecked_proposals', stdout=out)
        return out.getvalue()

    def test_als_set_dies_passen_a_moderacio_encara_que_l_autor_ja_no_hi_sigui(self, client, valley):
        old, recent, orphan = (to_check(client) for _ in range(3))
        done = make_proposal(status='approved')
        now = timezone.now()
        for pid, age in ((old, timedelta(days=7, minutes=1)), (recent, timedelta(days=6, hours=23)),
                         (orphan, timedelta(days=8))):
            sql('UPDATE proposals.refuge_proposals SET created_at = %s WHERE id = %s', [now - age, pid])
        sql('UPDATE proposals.refuge_proposals SET creator_uid = NULL WHERE id = %s', [orphan])
        assert '2' in self.run()
        assert [proposal_row(p)['status'] for p in (old, recent, orphan, done)] == [
            'pending', 'to_check', 'pending', 'approved']
        assert '0' in self.run()

    def test_un_error_surt_amb_codi(self):
        with patch('apps.proposals.services.release_unchecked', side_effect=RuntimeError('x')):
            with pytest.raises(CommandError):
                self.run()


class TestSimultani:
    pytestmark = threads

    def job(self, services, pid, altitude):
        def run():
            with rls_context(uid='c0'):
                return services.confirm_proposal(proposal_id=pid, creator_uid='c0', payload={'altitude': altitude})
        return run

    def test_de_dues_confirmacions_alhora_nomes_en_val_una(self, commit_world, services, migrator_db,  # noqa: F811
                                                         django_db_blocker):
        pid = commit_world.proposal()
        with migrator_db.cursor() as cur:
            cur.execute("UPDATE proposals.refuge_proposals SET status = 'to_check' WHERE id = %s", [pid])
        with django_db_blocker.unblock():
            try:
                with transaction.atomic(), rls_context(uid='c0'):
                    services.confirm_proposal(proposal_id=pid, creator_uid='c0', payload={'altitude': 1})
                    locktype, finish = start_blocked(connections['default'], self.job(services, pid, 2))
                kind, error = finish()
            finally:
                connections.close_all()
        assert locktype and kind == 'err' and type(error).__name__ == 'ProposalAlreadyConfirmed'
        with migrator_db.cursor() as cur:
            cur.execute("SELECT status, payload->>'altitude' FROM proposals.refuge_proposals WHERE id = %s", [pid])
            assert cur.fetchone() == ('pending', '1')
