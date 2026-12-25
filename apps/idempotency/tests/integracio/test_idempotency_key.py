"""
`Idempotency-Key` als POST que creen files: reenviar-lo torna la primera resposta i no crea res.

Contra Postgres real amb el rol `app`. `ENDPOINTS` té una entrada per a cada endpoint que porta `@idempotent`.
"""
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import connection, transaction

from apps.accounts import services as account_services
from apps.accounts.tests.helpers import VERIFY, api_post, count_all, make_media, make_refuge, sql, user_claims
from apps.core.rls import rls_context
from apps.core.tests.concurrency import start_blocked
from apps.doubts.tests.helpers import make_answer, make_doubt, make_user
from apps.idempotency import services
from apps.idempotency.models import IdempotencyKey
from apps.proposals.tests.helpers import create_body
from apps.renovations.tests.helpers import new_body as renovation_body

pytestmark = [pytest.mark.db_infra, pytest.mark.integration, pytest.mark.real_permissions]

KEY = '1wm01d3ac2w-my3dcxsa-1'
TABLE = 'users.idempotency_keys'
DOUBTS = '/api/doubts/'

# nom -> (taula on crea la fila, funció que en prepara la ruta i el cos)
ENDPOINTS = {
    'proposta': ('proposals.refuge_proposals', lambda r: ('/api/refuges-proposals/', create_body())),
    'dubte': ('activity.doubts', lambda r: (DOUBTS, {'refuge_id': str(r.pk), 'message': 'Hi ha aigua?'})),
    'resposta': ('activity.answers', lambda r: (f'{DOUBTS}{make_doubt(r, "u2")}/answers/', {'message': 'Sí'})),
    'rèplica': ('activity.answers', lambda r: _reply(make_doubt(r, 'u2'))),
    'experiència': ('activity.experiences', lambda r: (
        '/api/experiences/', {'refuge_id': str(r.pk), 'comment': 'Net', 'condition': 2})),
    'reforma': ('activity.renovations', lambda r: ('/api/renovations/', renovation_body(r))),
    'denúncia de foto': ('moderation.media_reports', lambda r: (
        '/api/media/reports/', {'refuge_id': str(r.pk), 'media_key': make_media(r, 'u2').key, 'reason': 'violence_gore'})),
    'denúncia de text': ('moderation.media_reports', lambda r: (
        '/api/text-reports/', {'content_type': 'doubt', 'content_id': make_doubt(r, 'u2'), 'reason': 'hate_speech'})),
}


def _reply(doubt_id):
    return f'{DOUBTS}{doubt_id}/answers/{make_answer(doubt_id, "u2")}/', {'message': 'Doncs sí'}


def post(client, path, body, uid='u1', key=KEY):
    return api_post(client, path, user_claims(uid), body, **({} if key is None else {'HTTP_IDEMPOTENCY_KEY': key}))


@pytest.fixture
def refuge(db):
    for uid in ('u1', 'u2'):
        make_user(uid)
    return make_refuge()


@pytest.fixture
def doubt(refuge):
    """Cos d'un dubte vàlid."""
    return {'refuge_id': str(refuge.pk), 'message': 'Hi ha aigua?'}


# =================================== Reenviaments ===================================

@pytest.mark.parametrize('name', ENDPOINTS)
def test_reenviar_torna_la_primera_resposta_i_no_crea_res(client, refuge, _mock_audit_log, name):
    table, prepare = ENDPOINTS[name]
    path, body = prepare(refuge)
    before = count_all(table)
    first = post(client, path, body)
    assert first.status_code == 201, first.content
    audits = _mock_audit_log.call_count
    second = post(client, path, body)
    assert (second.status_code, second.json()) == (201, first.json())
    assert count_all(table) == before + 1
    assert _mock_audit_log.call_count == audits


def test_dues_claus_o_cap_clau_son_enviaments_diferents(client, refuge, doubt):
    keys = [KEY, 'una-altra', None, None]
    assert [post(client, DOUBTS, doubt, key=k).status_code for k in keys] == [201] * 4
    assert count_all('activity.doubts') == 4 and count_all(TABLE) == 2


def test_dos_usuaris_poden_tenir_la_mateixa_clau(client, refuge, doubt):
    ids = {post(client, DOUBTS, doubt, uid=uid).json()['id'] for uid in ('u1', 'u2')}
    assert len(ids) == 2 and count_all('activity.doubts') == 2


def test_despres_d_un_error_la_clau_queda_lliure(client, refuge, doubt):
    with patch('apps.doubts.services.create_doubt', side_effect=RuntimeError('BD caiguda')):
        assert post(client, DOUBTS, doubt).status_code == 500
    assert count_all(TABLE) == 0
    assert post(client, DOUBTS, doubt).status_code == 201
    assert count_all('activity.doubts') == 1


def test_un_409_de_possibles_duplicats_no_es_desa(client, refuge):
    body = create_body(name=refuge.name, coord={'lat': 42.5, 'long': 1.5})
    assert [post(client, '/api/refuges-proposals/', body).status_code for _ in range(2)] == [409, 409]
    assert count_all(TABLE) == 0


@pytest.mark.parametrize('change', ['cos', 'ruta'])
def test_mateixa_clau_per_a_una_altra_peticio_422(client, refuge, doubt, change):
    assert post(client, DOUBTS, doubt).status_code == 201
    path, body = DOUBTS, {**doubt, 'message': 'I llenya?'}
    if change == 'ruta':
        path, body = '/api/experiences/', doubt
    response = post(client, path, body)
    assert response.status_code == 422 and response.json()['code'] == 'idempotency_key_reused'
    assert count_all('activity.doubts') == 1


@pytest.mark.parametrize('key', ['', 'amb espai', 'x' * 256, 'ñ'])
def test_clau_mal_formada_400(client, refuge, doubt, key):
    response = post(client, DOUBTS, doubt, key=key)
    assert response.status_code == 400 and response.json()['code'] == 'idempotency_key_invalid'
    assert count_all('activity.doubts') == 0


def test_un_usuari_bloquejat_no_rep_la_resposta_desada(client, refuge, doubt):
    assert post(client, DOUBTS, doubt).status_code == 201
    sql("UPDATE users.users SET is_blocked = true, blocked_at = now() WHERE uid = 'u1'")
    response = post(client, DOUBTS, doubt)
    assert response.status_code == 403 and response.json()['code'] == 'user_blocked'


def test_si_no_es_pot_desar_la_clau_es_desfa_la_creacio(client, refuge, doubt):
    with patch.object(services, 'save_response', side_effect=RuntimeError('BD caiguda')):
        response = post(client, DOUBTS, doubt)
    assert response.status_code == 500 and set(response.json()) == {'error', 'error_id'}
    assert count_all('activity.doubts') == 0


# =================================== Caducitat, privacitat i compte ===================================

def _expire():
    with connection.cursor() as cur:
        cur.execute('SET LOCAL ROLE test_fixtures')
        cur.execute(f"UPDATE {TABLE} SET expire_at = now() - interval '1 second'")
        cur.execute('RESET ROLE')


def test_dura_7_dies_i_un_cop_caducada_es_pot_tornar_a_fer_servir(client, refuge, doubt):
    post(client, DOUBTS, doubt)
    assert sql(f"SELECT expire_at - now() = interval '7 days' FROM {TABLE}") == [(True,)]
    _expire()
    assert post(client, DOUBTS, doubt).status_code == 201
    assert count_all('activity.doubts') == 2 and count_all(TABLE) == 1


def test_un_enviament_nou_esborra_les_claus_caducades_de_tothom(client, refuge, doubt):
    for uid in ('u1', 'u2'):
        post(client, DOUBTS, doubt, uid=uid)
    _expire()
    post(client, DOUBTS, doubt, key='nova')
    assert sql(f'SELECT user_uid, key FROM {TABLE}') == [('u1', 'nova')]


def test_nomes_l_autor_veu_la_resposta_desada(client, refuge, doubt):
    post(client, DOUBTS, doubt)
    seen = {}
    for name, context in {'autor': {'uid': 'u1'}, 'altre': {'uid': 'u2'}, 'admin': {'uid': 'u2', 'is_admin': True},
                          'anònim': {}}.items():
        with rls_context(**context):
            seen[name] = IdempotencyKey.objects.count()
    assert seen == {'autor': 1, 'altre': 0, 'admin': 0, 'anònim': 0}


def test_esborrar_el_compte_esborra_les_seves_claus(client, refuge, doubt):
    for uid in ('u1', 'u2'):
        post(client, DOUBTS, doubt, uid=uid)
    account_services.delete_user('u1')
    assert sql(f'SELECT user_uid FROM {TABLE}') == [('u2',)]


# =================================== Dues peticions alhora ===================================

@pytest.fixture
def committed(migrator_db):
    """Un usuari i un refugi compromesos de debò; retorna l'ID del refugi."""
    def wipe():
        with migrator_db.cursor() as cur:
            cur.execute('DELETE FROM users.users')
            cur.execute('DELETE FROM refuges.refuges')

    wipe()
    with transaction.atomic(using='migrator'), migrator_db.cursor() as cur:
        cur.execute("INSERT INTO users.users (uid, age_confirmed_at, age_threshold) VALUES ('u1', now(), 14)")
        cur.execute("INSERT INTO users.user_public_profiles (uid) VALUES ('u1')")
        cur.execute("INSERT INTO refuges.refuges (name, coord, places) VALUES "
                    "('Conc', ST_GeogFromText('SRID=4326;POINT(1.5 42.5)'), 10) RETURNING id")
        refuge_id = str(cur.fetchone()[0])
        cur.execute('INSERT INTO refuges.refuge_amenities (refuge_id) VALUES (%s)', [refuge_id])
    yield refuge_id
    wipe()


@pytest.mark.slow
@pytest.mark.parametrize('first_commits', [True, False])
def test_dues_alhora_la_segona_espera_i_nomes_en_queda_una(committed, migrator_db, django_db_blocker, first_commits):
    from django.test import Client
    body = {'refuge_id': committed, 'message': 'Hi ha aigua?'}
    stored = {'id': 'resposta de la primera'}

    with django_db_blocker.unblock(), patch(VERIFY, return_value=user_claims('u1')):
        try:
            with rls_context(uid='u1'):
                digest = services.request_hash(DOUBTS, body)
                assert services.lock_and_find('u1', KEY, digest) is None
                services.save_response('u1', KEY, digest, 201, stored)
                locktype, finish = start_blocked(connection, lambda: post(Client(), DOUBTS, body))
                if not first_commits:
                    raise ZeroDivisionError         # la primera petició falla i es desfà
        except ZeroDivisionError:
            pass
        outcome, response = finish()
    assert locktype == 'advisory' and outcome == 'ok' and response.status_code == 201, response
    with migrator_db.cursor() as cur:
        cur.execute('SELECT count(*) FROM activity.doubts')
        created = cur.fetchone()[0]
    if first_commits:
        assert response.json() == stored and created == 0
    else:
        assert response.json()['message'] == body['message'] and created == 1


# =================================== Esquema i CORS ===================================

@pytest.mark.django_db
def test_cap_canvi_de_model_pendent_de_migrar():
    call_command('makemigrations', 'idempotency', check=True, dry_run=True, verbosity=0)


def test_el_navegador_pot_enviar_la_capcalera(client):
    response = client.options(DOUBTS, HTTP_ORIGIN='https://refugis.example', HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST',
                              HTTP_ACCESS_CONTROL_REQUEST_HEADERS='idempotency-key')
    assert 'idempotency-key' in response.headers['Access-Control-Allow-Headers']
