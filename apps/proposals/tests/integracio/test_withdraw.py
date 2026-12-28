import json
import logging
import uuid
from unittest.mock import patch

import pytest
from django.db import DatabaseError

from apps.proposals.tests.helpers import (
    MINE, PROPOSALS, admin_claims, api_delete, api_get, api_post, approve_url, cancel_url, count_proposals,
    create_body, delete_body, detail_url, make_proposal, proposal_row, refuge_ids, refuge_state, reject_url, sql,
    update_body, user_claims)

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]

NOT_FOUND = {'error': 'Proposal not found', 'code': 'proposal_not_found'}


@pytest.fixture
def refuge(world):
    return world[0]


def cancel(client, pid, claims=None):
    return api_post(client, cancel_url(pid), claims or user_claims('u1'))


def remove(client, pid, claims=None):
    return api_delete(client, detail_url(pid), claims or user_claims('u1'))


def mine(client, uid='u1'):
    return [item['id'] for item in api_get(client, MINE, user_claims(uid)).json()]


def queue(client):
    return {item['id']: item for item in api_get(client, PROPOSALS, admin_claims('adm')).json()}


def assert_not_found(response):
    assert (response.status_code, response.json()) == (404, NOT_FOUND)


@pytest.mark.parametrize('body', [lambda r: create_body(), update_body, delete_body])
def test_cancel_lar_una_pendent_de_qualsevol_tipus_l_esborra(client, refuge, body, r2):
    before = refuge_state(refuge.pk)
    pid = api_post(client, PROPOSALS, user_claims('u1'), body(refuge)).json()['id']
    r = cancel(client, pid)
    assert (r.status_code, r.content) == (204, b'')
    assert proposal_row(pid) is None and mine(client) == [] and pid not in queue(client)
    assert refuge_state(refuge.pk) == before and r2.deleted_keys() == set()


def test_cancel_lar_dos_cops_i_revisar_una_cancel_lada_404(client, world):
    pid, other, refuges = make_proposal(), make_proposal(minutes=1), refuge_ids()
    assert cancel(client, pid).status_code == 204
    assert_not_found(cancel(client, pid))
    for url in (approve_url(pid), reject_url(pid)):
        assert_not_found(api_post(client, url, admin_claims('adm')))
    assert refuge_ids() == refuges and mine(client) == [other]


@pytest.mark.parametrize('status', ['approved', 'rejected'])
def test_cancel_lar_una_de_revisada_409_i_no_canvia_res(client, world, status):
    pid = make_proposal(status=status, comment='Meu')
    before = proposal_row(pid)
    r = cancel(client, pid)
    assert (r.status_code, r.json()) == (409, {'error': f'Proposal is already {status}'})
    assert proposal_row(pid) == before


@pytest.mark.parametrize('action', ['create', 'update', 'delete'])
def test_eliminar_una_de_rebutjada_la_desvincula_i_en_conserva_el_registre(client, refuge, action):
    pid = make_proposal(action, refuge=None if action == 'create' else refuge, status='rejected', comment='Meu',
                        rejection_reason='No')
    before, state = proposal_row(pid), refuge_state(refuge.pk)
    r = remove(client, pid)
    assert (r.status_code, r.content) == (204, b'')
    assert proposal_row(pid) == {**before, 'creator_uid': None, 'comment': None}
    assert mine(client) == [] and queue(client)[pid]['creator_uid'] == 'unknown'
    assert refuge_state(refuge.pk) == state
    assert_not_found(remove(client, pid))


@pytest.mark.parametrize('action', ['create', 'update', 'delete'])
def test_eliminar_una_d_aprovada_409_i_no_canvia_res(client, refuge, action):
    pid = make_proposal(action, refuge=None if action == 'create' else refuge, status='approved', comment='Meu')
    before = proposal_row(pid)
    r = remove(client, pid)
    assert (r.status_code, r.json()) == (409, {'error': 'Proposal is already approved'})
    assert proposal_row(pid) == before and mine(client) == [pid]


def test_eliminar_una_de_pendent_409_i_no_canvia_res(client, world):
    pid = make_proposal(comment='Meu')
    before = proposal_row(pid)
    r = remove(client, pid)
    assert r.status_code == 409 and r.json()['code'] == 'proposal_pending'
    assert proposal_row(pid) == before


@pytest.mark.parametrize('claims', [user_claims('u2'), admin_claims('adm')])
@pytest.mark.parametrize('act,status', [(cancel, 'pending'), (cancel, 'approved'), (remove, 'rejected'),
                                        (remove, 'pending')])
def test_la_d_un_altre_404_tambe_per_a_un_admin(client, world, claims, act, status):
    for creator in ('u1', None):
        pid = make_proposal(creator=creator, status=status, comment='Meu')
        before = proposal_row(pid)
        assert_not_found(act(client, pid, claims))
        assert proposal_row(pid) == before


def test_un_admin_cancel_la_la_seva(client, world):
    pid = make_proposal(creator='adm')
    assert cancel(client, pid, admin_claims('adm')).status_code == 204
    assert proposal_row(pid) is None


@pytest.mark.parametrize('act', [cancel, remove])
@pytest.mark.parametrize('pid', [str(uuid.uuid4()), 'x', "1' OR '1'='1", 'a%00b'])
def test_id_inexistent_o_invalid_404(client, world, act, pid):
    assert_not_found(act(client, pid))


@pytest.mark.parametrize('change', ["is_blocked = true, blocked_at = now(), blocked_reason = 'strikes'", 'age_confirmed_at = NULL, age_threshold = NULL'])
def test_un_usuari_bloquejat_o_sense_edat_confirmada_pot_retirar_les_seves(client, world, change):
    pending, reviewed = make_proposal(), make_proposal(status='rejected', minutes=1)
    sql(f"UPDATE users.users SET {change} WHERE uid = 'u1'")
    assert cancel(client, pending).status_code == 204
    assert remove(client, reviewed).status_code == 204


def test_la_retirada_surt_de_la_copia_de_les_dades(client, world):
    from apps.accounts.data_export import export_user_data
    from apps.core.rls import rls_context
    pid = make_proposal(status='rejected', comment='Meu')

    def exported():
        with rls_context(uid='u1'):
            return json.dumps(export_user_data('u1', presign=str), default=str)
    assert pid in exported()
    remove(client, pid)
    assert pid not in exported()


@pytest.mark.parametrize('act', [cancel, remove])
def test_reenviar_una_de_retirada_en_crea_una_de_nova(client, world, act):
    def send(comment):
        return api_post(client, PROPOSALS, user_claims('u1'), create_body(comment), HTTP_IDEMPOTENCY_KEY=comment)
    first, other = send('Meu').json()['id'], send('Altra').json()['id']
    if act is remove:
        api_post(client, reject_url(first), admin_claims('adm'))
    assert act(client, first).status_code == 204
    again = send('Meu')
    assert send('Altra').json()['id'] == other
    assert again.status_code == 201 and again.json()['id'] != first
    assert sorted(mine(client)) == sorted([again.json()['id'], other])


def test_retirar_no_avisa_ningu(client, world):
    pending, reviewed = make_proposal(), make_proposal(status='rejected', minutes=1)
    with patch('apps.proposals.services.notify') as notify:
        cancel(client, pending)
        remove(client, reviewed)
    notify.assert_not_called()


@pytest.mark.parametrize('act,service', [(cancel, 'cancel_proposal'), (remove, 'remove_proposal')])
def test_error_de_bd_500_amb_error_id(client, world, caplog, act, service):
    pid = make_proposal()
    with patch(f'apps.proposals.services.{service}', side_effect=DatabaseError('secret')), \
            caplog.at_level(logging.ERROR):
        r = act(client, pid)
    assert r.status_code == 500 and set(r.json()) == {'error', 'error_id'} and 'secret' not in r.content.decode()
    assert count_proposals() == 1
