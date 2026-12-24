"""Autenticació i permisos comuns a tota l'API: el token, el perfil i el rol d'admin.

L'emulador emet tokens sense signar i, quan l'API hi treballa, el SDK de Firebase no en mira ni la signatura ni la
caducitat: aquí només es pot comprovar la resta del token (projecte, emissor, usuari).
"""
import base64
import json
import os
import subprocess
import sys
import time

import pytest
import requests

from apps.core.e2e.tokens import PROJECT
from apps.core.seeding import seed_id, seed_uid

UNKNOWN = '00000000-0000-7000-8000-000000000000'
REFUGE, ITEM, USER = f'/refuges/{UNKNOWN}', UNKNOWN, f"/users/{seed_uid('ningu')}"
# Tot el que demana usuari. Els ids no existeixen: si mai fallés un permís, el test no canviaria res.
UNDER_REFUGES = [                                   # el middleware les deixa passar: només les protegeix la vista
    ('GET', '/refuges/elevation/'), ('GET', f'{REFUGE}/media/'), ('DELETE', f'{REFUGE}/media/clau.webp/'),
    ('GET', f'{REFUGE}/renovations/'), ('GET', f'{REFUGE}/visits/'), ('POST', f'{REFUGE}/visits/2030-01-01/'),
    ('PATCH', f'{REFUGE}/visits/2030-01-01/'), ('DELETE', f'{REFUGE}/visits/2030-01-01/'),
]
ADMIN_ONLY = [
    ('GET', '/admin/media-reports/'), ('PATCH', f'/admin/media-reports/{ITEM}/'), ('GET', '/refuges-proposals/'),
    ('POST', f'/refuges-proposals/{ITEM}/approve/'), ('POST', f'/refuges-proposals/{ITEM}/reject/'),
]
PRIVATE = [
    ('GET', f'{USER}/'), ('PATCH', f'{USER}/'), ('DELETE', f'{USER}/avatar/'), ('PATCH', f'{USER}/age-confirmation/'),
    ('GET', f'{USER}/favorite-refuges/'), ('POST', f'{USER}/favorite-refuges/'),
    ('DELETE', f'{USER}/favorite-refuges/{ITEM}/'), ('GET', f'{USER}/visited-refuges/'),
    ('POST', f'{USER}/visited-refuges/'), ('DELETE', f'{USER}/visited-refuges/{ITEM}/'), ('GET', f'{USER}/visits/'),
    ('GET', f'{USER}/moderation-notices/'), ('GET', f'/doubts/?refuge_id={ITEM}'), ('POST', '/doubts/'),
    ('DELETE', f'/doubts/{ITEM}/'), ('POST', f'/doubts/{ITEM}/answers/'), ('POST', f'/doubts/{ITEM}/answers/{ITEM}/'),
    ('DELETE', f'/doubts/{ITEM}/answers/{ITEM}/'), ('GET', f'/experiences/?refuge_id={ITEM}'),
    ('POST', '/experiences/'), ('PATCH', f'/experiences/{ITEM}/'), ('DELETE', f'/experiences/{ITEM}/'),
    ('GET', '/renovations/'), ('POST', '/renovations/'), ('GET', f'/renovations/{ITEM}/'),
    ('PATCH', f'/renovations/{ITEM}/'), ('DELETE', f'/renovations/{ITEM}/'),
    ('POST', f'/renovations/{ITEM}/participants/'), ('DELETE', f'/renovations/{ITEM}/participants/ningu/'),
    ('POST', '/refuges-proposals/'), ('GET', '/my-refuges-proposals/'), ('POST', '/media/upload-intents/'),
    ('POST', '/media/upload-intents/confirm/'), ('POST', '/media/reports/'),
]
PUBLIC = ['/health/', '/refuges/?limit=1', f"/refuges/{seed_id('llac')}/"]


def encode(part):
    return base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip('=')


def unsigned(**claims):
    """Token sense signar com els de l'emulador; `claims` en canvia els camps (`None` els treu)."""
    now = int(time.time())
    payload = {'iss': f'https://securetoken.google.com/{PROJECT}', 'aud': PROJECT, 'sub': seed_uid('anna'),
               'iat': now, 'exp': now + 3600, **claims}
    payload = {key: value for key, value in payload.items() if value is not None}
    return f"{encode({'alg': 'none', 'typ': 'JWT'})}.{encode(payload)}."


def bearer(token):
    return {'Authorization': f'Bearer {token}'}


@pytest.fixture(scope='module')
def member(make_user):
    return make_user()


@pytest.fixture(scope='module')
def without_profile(login):
    return login(seed_uid('e2e-sense-perfil'))


def test_sense_token_nomes_es_llegeix_el_que_es_public(anonymous):
    routes = UNDER_REFUGES + ADMIN_ONLY + PRIVATE + [('POST', '/users/'), ('DELETE', f'{USER}/')]
    answers = {route: anonymous.request(*route).status_code for route in routes}
    assert answers == dict.fromkeys(routes, 401)
    assert {path: anonymous.get(path).status_code for path in PUBLIC} == dict.fromkeys(PUBLIC, 200)


def test_sense_perfil_tot_demana_crear_lo(without_profile):
    routes = UNDER_REFUGES + ADMIN_ONLY + PRIVATE
    answers = {}
    for route in routes:
        response = without_profile.request(*route)
        answers[route] = (response.status_code, response.json().get('code'))
    assert answers == dict.fromkeys(routes, (403, 'profile_required'))
    assert {path: without_profile.get(path).status_code for path in PUBLIC} == dict.fromkeys(PUBLIC, 200)


def test_les_rutes_d_admin_nomes_son_per_a_admins(member, admin):
    assert {route: member.request(*route).status_code for route in ADMIN_ONLY} == dict.fromkeys(ADMIN_ONLY, 403)
    assert admin.get('/admin/media-reports/').status_code == 200
    assert admin.get('/refuges-proposals/').status_code == 200


@pytest.mark.parametrize('role', ['Admin', 'admin ', 'administrator', True, ['admin'], {'admin': True}, ''])
def test_el_rol_ha_de_ser_exactament_admin(anonymous, member, role):
    headers = bearer(unsigned(sub=member.uid, role=role))
    assert anonymous.get(f'/users/{member.uid}/', headers=headers).status_code == 200          # el token és bo
    assert anonymous.get('/admin/media-reports/', headers=headers).status_code == 403


@pytest.fixture
def temporary_admin(make_user, login):
    """Admin amb perfil, un token que encara val una hora i el segon en què es va emetre ja passat."""
    client = login(make_user().uid, admin=True)
    assert client.get('/admin/media-reports/').status_code == 200
    time.sleep(1.1)                                 # Firebase compara la data d'emissió i la de revocació en segons
    return client


def test_un_admin_retirat_perd_l_acces_a_l_instant(temporary_admin, anonymous, tokens):
    uid, old = temporary_admin.uid, bearer(tokens.token(temporary_admin.uid))
    env = {**os.environ, 'FIREBASE_AUTH_EMULATOR_HOST': os.environ['E2E_AUTH_HOST'], 'GCLOUD_PROJECT': PROJECT,
           'PYTHONUTF8': '1'}
    env.pop('TESTING', None)
    result = subprocess.run([sys.executable, 'scripts/manage_admins.py', 'remove', uid], env=env, check=False,
                            capture_output=True, text=True, encoding='utf-8', timeout=120)
    assert "Permisos d'admin eliminats" in result.stdout, result.stdout + result.stderr
    for path in ('/admin/media-reports/', '/refuges-proposals/', f'/users/{uid}/', PUBLIC[1]):
        response = anonymous.get(path, headers=old)
        assert (response.status_code, response.json()['message']) == (401, 'Token revocat'), path


def test_un_admin_deshabilitat_perd_l_acces_a_l_instant(temporary_admin, anonymous, tokens):
    old = bearer(tokens.token(temporary_admin.uid))
    tokens.disable(temporary_admin.uid)
    response = anonymous.get('/admin/media-reports/', headers=old)
    assert (response.status_code, response.json()['message']) == (401, 'Token revocat')


def test_el_missatge_diu_que_li_passa_al_token(anonymous):
    path = f"/users/{seed_uid('anna')}/"
    response = anonymous.get(path)
    assert (response.status_code, response.json()) == (
        401, {'error': 'No autenticat', 'message': "Token d'autenticació no proporcionat"})
    response = anonymous.get(path, headers=bearer('x.y.z'))
    assert (response.status_code, response.json()) == (401, {'error': 'No autenticat', 'message': 'Token invàlid'})


NOT_BEARER = ['Bearer', 'Basic YTpi', 'Token abc', 'abc', 'Bearer a b', 'Bearer,abc']


def test_una_capcalera_que_no_es_bearer(anonymous):
    for header in NOT_BEARER:
        headers = {'Authorization': header}
        response = anonymous.get('/renovations/', headers=headers)
        assert (response.status_code, response.json()['message']) == (401, 'Format de token invàlid')
        assert anonymous.get(f'{REFUGE}/media/', headers=headers).status_code == 401


def test_una_capcalera_que_no_es_bearer_tampoc_val_on_no_cal_token(anonymous):
    """Una capçalera d'autenticació mal formada és un error del client: no se'l tracta com a anònim."""
    answers = {header: anonymous.get(PUBLIC[1], headers={'Authorization': header}).status_code
               for header in NOT_BEARER}
    assert answers == dict.fromkeys(NOT_BEARER, 401)


@pytest.mark.parametrize('token', [
    'x.y.z', 'abc', '..', 'é.é.é',
    unsigned(aud='un-altre-projecte'), unsigned(iss='https://securetoken.google.com/un-altre-projecte'),
    unsigned(aud='un-altre-projecte', iss='https://securetoken.google.com/un-altre-projecte', role='admin'),
    unsigned(aud=None), unsigned(iss=None), unsigned(sub=None), unsigned(sub=''), unsigned(sub=7),
    unsigned(sub='x' * 129),
    unsigned(aud='https://identitytoolkit.googleapis.com/google.identity.identitytoolkit.v1.IdentityToolkit'),
], ids=['trencat', 'sense-parts', 'buit', 'no-ascii', 'altre-projecte', 'altre-emissor', 'admin-d-un-altre-projecte',
        'sense-projecte', 'sense-emissor', 'sense-usuari', 'usuari-buit', 'usuari-numeric', 'usuari-massa-llarg',
        'token-personalitzat'])
def test_un_token_dolent_es_rebutja_a_tot_arreu(anonymous, token):
    """També a les rutes públiques: qui envia un token espera que se'l reconegui."""
    headers = {'Authorization': f'Bearer {token}'.encode()}
    for path in ('/renovations/', '/admin/media-reports/', *PUBLIC):
        response = anonymous.get(path, headers=headers)
        assert response.status_code == 401, path
        assert set(response.json()) == {'error', 'message'}
        assert 'Traceback' not in response.text and 'Firebase' not in response.text


def test_l_esquema_bearer_no_distingeix_majuscules(tokens, anonymous, member):
    path = f'/users/{member.uid}/'
    for scheme in ('bearer', 'BEARER', 'Bearer  '):
        headers = {'Authorization': f'{scheme} {tokens.token(member.uid)}'}
        assert anonymous.get(path, headers=headers).json()['uid'] == member.uid


def test_el_token_nomes_val_a_la_capcalera(tokens, anonymous, member):
    token, path = tokens.token(member.uid), f'/users/{member.uid}/'
    assert anonymous.get(path, params={'token': token, 'access_token': token}).status_code == 401
    assert anonymous.get(path, headers={'X-Authorization': f'Bearer {token}', 'X-User-Uid': member.uid},
                         cookies={'token': token}).status_code == 401


def test_el_mateix_refugi_segons_qui_el_mira(anonymous, member, admin):
    path = f"/refuges/{seed_id('llac')}/"
    public, logged, moderator = (client.get(path).json() for client in (anonymous, member, admin))
    assert set(logged) - set(public) == {'images_metadata'}
    assert set(moderator) - set(logged) == {'visitors'}


def test_les_rutes_que_no_existeixen(anonymous, admin):
    for path in ('/cache/stats/', '/cache/clear/', '/aixo-no-existeix/'):
        assert admin.get(path).status_code == 404
        assert anonymous.get(path).status_code == 401                      # sense token no es diu si hi són


def test_la_documentacio_es_publica(anonymous):
    for path, kind in (('/swagger/', 'text/html'), ('/redoc/', 'text/html'), ('/swagger.json', 'application/json'),
                       ('/swagger.yaml', 'application/yaml')):
        response = requests.get(f'{anonymous.base_url}{path}', timeout=90)
        assert response.status_code == 200
        assert response.headers['Content-Type'].startswith(kind)


def test_l_admin_de_django_no_es_veu_sense_token(anonymous):
    for path in ('/admin/', '/admin/login/'):
        assert requests.get(f'{anonymous.base_url}{path}', timeout=90).status_code == 401


def test_l_admin_de_django_no_accepta_un_token_de_l_api(anonymous, tokens, member):
    response = requests.get(f'{anonymous.base_url}/admin/', headers=bearer(tokens.token(member.uid)),
                            allow_redirects=False, timeout=90)
    assert response.status_code == 302 and '/admin/login/' in response.headers['Location']


def test_l_esquema_openapi_descriu_les_rutes(anonymous, tokens, member):
    response = requests.get(f'{anonymous.base_url}/swagger.json', headers=bearer(tokens.token(member.uid)), timeout=90)
    assert response.status_code == 200
    schema = response.json()
    paths = {schema['basePath'].rstrip('/') + path for path in schema['paths']}
    assert {'/api/health/', '/api/refuges/', '/api/users/', '/api/users/{uid}/'} <= paths
