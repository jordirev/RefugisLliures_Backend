"""
Una visita existeix mentre hi ha algu apuntat (decisio del PO): quan se'n va l'ultim, desapareix en el mateix moment i
es pot tornar a crear. Tambe quan el que marxa es el compte de l'usuari (cascada d'`users.users`).
"""
from unittest import mock

import pytest

from apps.core.rls import rls_context
from apps.visits.tests.helpers import (
    api_delete, api_get, api_post, day, make_refuge, make_user, make_visit, participant_rows, refuge_visits_url, sql,
    total_of, user_claims, user_visits_url, visit_rows, visit_services, visit_url)

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.integration, pytest.mark.real_permissions]


@pytest.fixture
def scene():
    for u in ('u1', 'u2', 'u3'):
        make_user(u)
    return make_refuge(name='R1'), make_refuge(name='R2', lat=43)


# ---------- remove_visitor ----------

def test_treure_l_ultim_participant_fa_desapareixer_la_visita(scene):
    r1, _ = scene
    vid = make_visit(r1, day(2), {'u1': 3})
    with rls_context(uid='u1'):
        visit_services().remove_visitor('u1', r1.pk, day(2))
    assert visit_rows(r1) == [] and total_of(vid) == 0


def test_treure_un_participant_quan_en_queden_d_altres_no_esborra_la_visita(scene):
    r1, _ = scene
    vid = make_visit(r1, day(2), {'u1': 3, 'u2': 2})
    with rls_context(uid='u1'):
        visit_services().remove_visitor('u1', r1.pk, day(2))
    assert participant_rows(vid) == {'u2': 2} and total_of(vid) == 2


def test_nomes_desapareix_la_visita_que_s_ha_quedat_sense_ningu(scene):
    r1, r2 = scene
    make_visit(r1, day(2), {'u1': 1})
    b = make_visit(r1, day(3), {'u1': 1, 'u2': 1})
    c = make_visit(r2, day(2), {'u1': 1})
    with rls_context(uid='u1'):
        visit_services().remove_visitor('u1', r1.pk, day(2))
    assert set(visit_rows()) == {b, c}


def test_es_pot_tornar_a_apuntar_despres_de_quedar_se_sense_ningu(scene):
    r1, _ = scene
    make_visit(r1, day(2), {'u1': 3})
    S = visit_services()
    with rls_context(uid='u1'):
        S.remove_visitor('u1', r1.pk, day(2))
    with rls_context(uid='u2'):
        v = S.create_visit('u2', r1.pk, day(2), 4)
    assert (v.total_visitors, v.is_visitor, v.num_visitors) == (4, True, 4)
    assert len(visit_rows(r1)) == 1


# ---------- esborrat d'usuari (cascada users.users -> participants) ----------

def test_delete_user_que_era_l_unic_participant_fa_desapareixer_la_visita(scene):
    r1, r2 = scene
    make_visit(r1, day(2), {'u1': 3})
    shared = make_visit(r2, day(2), {'u1': 1, 'u2': 2})
    from apps.accounts import services as accounts
    with mock.patch.object(accounts, '_delete_firebase_account'):
        accounts.delete_user('u1')
    assert visit_rows() == [shared]
    assert participant_rows(shared) == {'u2': 2} and total_of(shared) == 2


def test_delete_usuari_per_http_fa_desapareixer_les_visites_on_era_sol(client, scene):
    r1, _ = scene
    make_visit(r1, day(2), {'u1': 3})
    shared = make_visit(r1, day(3), {'u1': 1, 'u2': 2})
    assert api_delete(client, '/api/users/u1/', user_claims('u1')).status_code == 204
    assert visit_rows(r1) == [shared]
    items = api_get(client, refuge_visits_url(r1.pk), user_claims('u2')).json()['result']
    assert [(i['date'], i['total_visitors']) for i in items] == [(str(day(3)), 2)]


def test_delete_d_un_usuari_amb_moltes_visites(scene):
    r1, r2 = scene
    for i in range(1, 6):
        make_visit(r1, day(i), {'u1': 1})
    keep = make_visit(r2, day(1), {'u1': 1, 'u3': 1})
    sql('DELETE FROM users.users WHERE uid = %s', ['u1'])
    assert visit_rows() == [keep]


# ---------- contracte HTTP ----------

def test_http_apuntar_sortir_i_tornar_a_apuntar(client, scene):
    r1, _ = scene
    url = visit_url(r1.pk, day(2))
    assert api_post(client, url, user_claims('u1'), {'num_visitors': 3}).status_code == 201
    assert api_post(client, url, user_claims('u2'), {'num_visitors': 2}).json()['visit']['total_visitors'] == 5
    assert api_delete(client, url, user_claims('u1')).status_code == 200
    item = api_get(client, refuge_visits_url(r1.pk), user_claims('u1')).json()['result'][0]
    assert (item['total_visitors'], item['is_visitor']) == (2, False)
    resp = api_delete(client, url, user_claims('u2'))
    assert resp.status_code == 200 and resp.json() == {'message': 'Visitant eliminat correctament'}
    assert api_get(client, refuge_visits_url(r1.pk), user_claims('u1')).json() == {'result': []}
    assert api_get(client, user_visits_url('u2'), user_claims('u2')).json() == {'result': []}
    # ja no hi ha visita: DELETE torna a donar 404 i es pot tornar a crear
    assert api_delete(client, url, user_claims('u2')).status_code == 404
    again = api_post(client, url, user_claims('u2'), {'num_visitors': 1})
    assert again.status_code == 201 and again.json()['visit']['total_visitors'] == 1


def test_delete_http_no_deixa_el_total_mal_per_als_qui_queden(client, scene):
    r1, _ = scene
    make_visit(r1, day(2), {'u1': 3, 'u2': 2, 'u3': 4})
    api_delete(client, visit_url(r1.pk, day(2)), user_claims('u1'))
    item = api_get(client, refuge_visits_url(r1.pk), user_claims('u2')).json()['result'][0]
    assert (item['total_visitors'], item['is_visitor'], item['num_visitors']) == (6, True, 2)
