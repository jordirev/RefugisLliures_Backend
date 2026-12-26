"""App Check: quines rutes protegeix, què accepta i què fa cada mode."""
import time
from unittest.mock import Mock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import Client
from django.urls import URLPattern, get_resolver
from firebase_admin import app_check as sdk
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

from apps.core import app_check
from apps.core.app_check import PROTECTED, problem

pytestmark = pytest.mark.unit

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _token(key=KEY, project='refugis', **claims):
    now = int(time.time())
    payload = {'iss': 'https://firebaseappcheck.googleapis.com/1', 'aud': ['projects/1', f'projects/{project}'],
               'sub': '1:1:android:abc', 'iat': now, 'exp': now + 3600, **claims}
    return jwt.encode(payload, key, algorithm='RS256', headers={'kid': 'k', 'typ': 'JWT'})


@pytest.fixture
def google():
    """El verificador real del SDK, amb la nostra clau en lloc de les de Google."""
    service = sdk._AppCheckService(Mock(project_id='refugis'))
    service._jwks_client = Mock(get_signing_key_from_jwt=Mock(return_value=Mock(key=KEY.public_key())))
    with patch.object(sdk, '_get_app_check_service', return_value=service):
        yield service._jwks_client


class TestToken:
    def test_accepta_el_de_la_nostra_app(self, google):
        assert problem(_token()) is None

    @pytest.mark.parametrize('token', [
        _token(key=OTHER_KEY),
        _token(project='un-altre'),
        _token(iss='https://securetoken.google.com/refugis'),
        _token(exp=int(time.time()) - 10),
        'no-es-un-token',
    ], ids=['altra clau', 'altre projecte', 'token de sessió', 'caducat', 'text'])
    def test_rebutja_la_resta(self, google, token):
        assert problem(token) == 'invalid'

    @pytest.mark.parametrize('token', [None, ''])
    def test_sense_token(self, token):
        assert problem(token) == 'missing'

    def test_clau_desconeguda(self, google):
        google.get_signing_key_from_jwt.side_effect = PyJWKClientError('cap clau')
        assert problem(_token()) == 'invalid'

    def test_google_no_respon(self, google):
        google.get_signing_key_from_jwt.side_effect = PyJWKClientConnectionError('timeout')
        assert problem(_token()) == 'unavailable'


@pytest.fixture
def client(settings):
    settings.APP_CHECK_MODE = 'enforce'
    settings.RATE_LIMIT_ENABLED = False
    with patch('apps.auth.middleware.auth.verify_id_token', return_value={'uid': 'u1'}):
        yield Client(headers={'Authorization': 'Bearer t'}, raise_request_exception=False)


def _rejected(response):
    return response.status_code == 403 and response.json().get('code') == 'app_check_failed'


class TestMiddleware:
    def test_rebutja_un_post_protegit_sense_token(self, client):
        assert _rejected(client.post('/api/doubts/', {}, content_type='application/json'))

    def test_deixa_passar_el_token_bo(self, client):
        with patch.object(app_check, 'problem', return_value=None) as check:
            response = client.post('/api/doubts/', {}, content_type='application/json',
                                   headers={'X-Firebase-AppCheck': 'bo'})
        check.assert_called_once_with('bo')
        assert not _rejected(response)

    @pytest.mark.parametrize('method, path', [
        ('post', '/api/refuges/r1/visits/2027-01-02/'),
        ('patch', '/api/refuges/r1/visits/2027-01-02/'),
        ('get', '/api/admin/media-reports/'),
        ('head', '/api/admin/media-reports/'),
        ('patch', '/api/admin/text-reports/t1/'),
        ('get', '/api/users/u1/moderation-notices/'),
        ('post', '/api/refuges-proposals/p1/approve/'),
    ])
    def test_visites_i_moderacio(self, client, method, path):
        with patch.object(app_check, 'problem', return_value='missing'):
            assert getattr(client, method)(path).status_code == 403

    def test_les_lectures_queden_obertes(self, client):
        assert not _rejected(client.get('/api/doubts/'))

    def test_un_post_no_protegit_passa(self, client):
        assert not _rejected(client.post('/api/users/u1/favorite-refuges/', {}, content_type='application/json'))

    @pytest.mark.parametrize('mode, logged', [('off', False), ('observe', True)])
    def test_els_altres_modes_no_rebutgen(self, client, settings, mode, logged):
        settings.APP_CHECK_MODE = mode
        with patch.object(app_check.logger, 'warning') as warning:
            assert not _rejected(client.post('/api/doubts/', {}, content_type='application/json'))
        assert warning.called is logged


def _names(patterns):
    for pattern in patterns:
        if isinstance(pattern, URLPattern):
            yield pattern.name
        else:
            yield from _names(pattern.url_patterns)


def test_les_rutes_protegides_existeixen():
    assert {name for _, name in PROTECTED} <= set(_names(get_resolver().url_patterns))
