"""Les respostes i els logs d'autenticació no filtren detalls interns ni identificadors personals."""
import json
from unittest.mock import patch

import pytest
from django.http import HttpResponse
from django.test import RequestFactory
from firebase_admin import auth

from apps.auth.middleware import FirebaseAuthenticationMiddleware

pytestmark = pytest.mark.unit

VERIFY = 'apps.auth.middleware.auth.verify_id_token'


def _request(token='tok'):
    return RequestFactory().get('/api/users/', HTTP_AUTHORIZATION=f'Bearer {token}')


def _middleware():
    return FirebaseAuthenticationMiddleware(lambda req: HttpResponse())


def test_error_inesperat_no_retorna_el_detall_al_client():
    secret = 'Failed to connect to 10.1.2.3:5432 as app password=hunter2'
    with patch(VERIFY, side_effect=RuntimeError(secret)):
        r = _middleware().process_request(_request())
    assert r.status_code == 401
    assert secret not in r.content.decode()
    assert 'hunter2' not in r.content.decode()


def _logged(mock_logger):
    return ' '.join(str(c) for c in mock_logger.method_calls)


def test_error_inesperat_no_registra_el_missatge_original():
    with patch('apps.auth.middleware.logger') as log,             patch(VERIFY, side_effect=RuntimeError('detall-intern-secret')):
        _middleware().process_request(_request())
    assert 'detall-intern-secret' not in _logged(log)
    assert 'RuntimeError' in _logged(log)


def test_token_valid_no_registra_l_uid():
    with patch('apps.auth.middleware.logger') as log,             patch(VERIFY, return_value={'uid': 'uid-molt-personal', 'role': 'user'}):
        r = _middleware().process_request(_request())
    assert r is None
    assert 'uid-molt-personal' not in _logged(log)


@pytest.mark.parametrize('text', ['aud\n2026-01-01 [ERROR] apps: fals', 'iss\r\x1b[2J', 'x' * 5_000],
                         ids=['salt-de-linia', 'control', 'llarg'])
def test_un_token_invalid_no_pot_escriure_al_log(text):
    """El SDK posa `alg`, `aud` i `iss` d'un token sense verificar al text de l'error."""
    with patch('apps.auth.middleware.logger') as log, patch(VERIFY, side_effect=auth.InvalidIdTokenError(text)):
        assert _middleware().process_request(_request()).status_code == 401
    assert text not in str(log.method_calls[0].args) and len(_logged(log)) < 200
    assert 'InvalidIdTokenError' in _logged(log)


# =================================== admins: comprovació de revocació ===================================

ADMIN = {'uid': 'adm', 'role': 'admin'}


def test_un_usuari_normal_no_fa_cap_crida_mes_a_firebase():
    with patch(VERIFY, return_value={'uid': 'u1'}) as verify:
        assert _middleware().process_request(_request()) is None
    verify.assert_called_once_with('tok')


def test_un_admin_es_torna_a_verificar_amb_la_revocacio():
    request = _request()
    with patch(VERIFY, return_value=ADMIN) as verify:
        assert _middleware().process_request(request) is None
    assert verify.call_args.kwargs == {'check_revoked': True}
    assert request.user_claims == ADMIN


@pytest.mark.parametrize('error, message', [
    (auth.RevokedIdTokenError('secret-intern'), 'Token revocat'),
    (auth.UserDisabledError('secret-intern'), 'Token revocat'),
    (auth.UserNotFoundError('secret-intern'), 'Error verificant el token'),
    (ConnectionError('secret-intern'), 'Error verificant el token'),
])
def test_si_la_comprovacio_falla_l_admin_no_entra(error, message):
    def verify(token, check_revoked=False):
        if check_revoked:
            raise error
        return ADMIN

    request = _request()
    with patch('apps.auth.middleware.logger') as log, patch(VERIFY, side_effect=verify):
        response = _middleware().process_request(request)
    assert (response.status_code, json.loads(response.content)['message']) == (401, message)
    assert not hasattr(request, 'user_claims') and not hasattr(request, 'user')
    assert 'secret-intern' not in response.content.decode() + _logged(log)
