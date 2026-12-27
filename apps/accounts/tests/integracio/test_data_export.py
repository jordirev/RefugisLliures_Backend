import json
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.data_export import export_user_data
from apps.accounts.tests.helpers import FAV, VIS, add_list_row, admin_claims, api_get, make_avatar, sql, user_claims
from apps.core.rls import rls_context
from apps.doubts.tests.helpers import make_answer, make_doubt
from apps.experiences.tests.helpers import make_experience
from apps.moderation.tests.helpers import make_intent, make_media, make_notice, make_refuge, make_report, make_user
from apps.notifications.services import register_device, update_settings
from apps.proposals.tests.helpers import make_proposal
from apps.renovations.tests.helpers import day, make_renovation

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]

URL = '/api/users/{}/data-export/'


@pytest.fixture(autouse=True)
def firebase_user(firebase_accounts):
    provider = SimpleNamespace(provider_id='google.com', email='u1@example.com', display_name='Nom real',
                               photo_url=None)
    firebase_accounts.get_user.return_value = SimpleNamespace(
        email='u1@example.com', email_verified=True, display_name='Nom real', phone_number=None, photo_url=None,
        provider_data=[provider],
        user_metadata=SimpleNamespace(creation_timestamp=1_700_000_000_000, last_sign_in_timestamp=None))


@pytest.fixture
def world():
    for uid in ('u1', 'u2', 'adm'):
        make_user(uid, username=f'nom-{uid}')
    refuge = make_refuge(name='Refugi A')
    for uid, other in (('u1', 'u2'), ('u2', 'u1')):
        add_list_row(FAV, uid, refuge)
        add_list_row(VIS, uid, refuge)
        make_experience(refuge, uid, comment=f'experiència de {uid}')
        doubt = make_doubt(refuge, uid, message=f'dubte de {uid}')
        make_answer(doubt, other, message=f'resposta de {other}')
        make_media(refuge, uid, key=f'foto-{uid}')
        make_avatar(uid, key=f'avatar-{uid}')
        make_intent(uid, refuge=refuge)
        make_proposal(creator=uid, comment=f'proposta de {uid}')
        make_notice(uid, statement=f'avís a {uid}')
        register_device(uid, f'token-{uid}')
        sql('INSERT INTO activity.visit_participants (refuge_id, visit_date, user_uid, num_visitors) '
            'VALUES (%s, %s, %s, 2)', [refuge.pk, day(3), uid])
        sql("INSERT INTO audit.audit_logs (actor_uid, action, target_type) VALUES (%s, 'media.delete', 'media')", [uid])
    make_renovation(refuge, 'u1', ini=day(2), fin=day(3), participants=['u2'], description='reforma de u1')
    make_renovation(refuge, 'u2', ini=day(9), fin=day(9), participants=['u1'], description='reforma de u2')
    with rls_context('u1'):
        update_settings('u1', {'proposals': False})
    make_report(refuge, 'foto-u2', 'u1', details='denúncia de u1', creator='u2')
    make_report(refuge, 'foto-u1', 'u2', details='denúncia de u2', creator='u1')
    return refuge


def test_porta_totes_les_dades_propies_i_cap_d_altri(client, world):
    response = api_get(client, URL.format('u1'), user_claims('u1'))
    assert response.status_code == 200 and response['Cache-Control'] == 'no-store'
    data = response.json()
    assert data['account']['username'] == 'nom-u1'
    assert data['sign_in']['email'] == 'u1@example.com'
    assert data['sign_in']['providers'][0]['provider'] == 'google.com'
    assert data['sign_in']['last_sign_in_at'] is None
    empty = [f'{group}.{name}' for group in ('activity', 'moderation', 'notifications')
             for name, rows in data[group].items() if not rows]
    assert empty == ['activity.renovations_expelled']
    assert data['activity']['favourite_refuges'][0]['refuge_name'] == 'Refugi A'
    assert data['activity']['renovations_created'][0]['description'] == 'reforma de u1'
    joined = data['activity']['renovations_joined'][0]
    assert joined['ini_date'] == joined['fin_date'] == day(9).isoformat()
    named = [joined, data['activity']['answers'][0], data['media'][0], data['moderation']['reports_sent'][0]]
    assert [row['refuge_name'] for row in named] == ['Refugi A'] * 4
    assert data['notifications']['muted'] == ['proposals']
    assert [m['key'] for m in data['media']] == ['foto-u1'] and 'foto-u1' in data['media'][0]['url']
    assert [a['key'] for a in data['avatar']] == ['avatar-u1']
    assert len(data['uploads_in_progress']) == 1 and len(data['action_log']) == 1
    text = json.dumps(data, ensure_ascii=False)
    for foreign in ('experiència de u2', 'dubte de u2', 'resposta de u2', 'reforma de u2', 'proposta de u2',
                    'avís a u2', 'denúncia de u2', 'token-u2', 'nom-u2', 'avatar-u2'):
        assert foreign not in text, foreign


def test_no_revela_els_registres_amb_retencio_legal(client, world):
    sql("INSERT INTO audit.audit_logs (subject_uid, action, legal_hold) "
        "VALUES ('u1', 'moderation.hash_block', true)")
    data = api_get(client, URL.format('u1'), user_claims('u1')).json()
    assert [entry['action'] for entry in data['action_log']] == ['media.delete']


@pytest.mark.parametrize('claims, expected', [(None, 401), (user_claims('u2'), 403), (admin_claims('adm'), 403)])
def test_nomes_la_mateixa_persona(client, world, claims, expected):
    assert api_get(client, URL.format('u1'), claims).status_code == expected


def test_un_bloquejat_tambe_hi_te_dret(client, world):
    sql("UPDATE users.users SET is_blocked = true, blocked_reason = 'strikes', blocked_at = now() WHERE uid = 'u1'")
    data = api_get(client, URL.format('u1'), user_claims('u1')).json()
    assert data['account']['blocked_reason'] == 'strikes'


def test_error_de_firebase_es_un_500_sense_detalls(client, world, firebase_accounts):
    firebase_accounts.get_user.side_effect = RuntimeError('secret')
    response = api_get(client, URL.format('u1'), user_claims('u1'))
    assert response.status_code == 500 and set(response.json()) == {'error', 'error_id'}
    assert 'secret' not in response.content.decode()


# Una taula nova amb dades d'una persona ha de sortir a la còpia, o a la llista de sota amb el motiu.
NOT_EXPORTED = {
    'users.idempotency_keys': 'resposta repetida del que ja surt a la còpia; caduca als 7 dies',
    'users.user_public_profiles': 'surt a `account`',
}


def test_cap_taula_amb_dades_d_usuari_queda_fora(world):
    tables = sql("SELECT DISTINCT n.nspname || '.' || c.relname FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
                 "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE k.contype = 'f' "
                 "AND k.confrelid = 'users.users'::regclass")
    with CaptureQueriesContext(connection) as queries:
        export_user_data('u1', lambda key: key)
    executed = ' '.join(query['sql'] for query in queries).replace('"', '')
    assert {table for (table,) in tables if table not in executed} <= set(NOT_EXPORTED)
