import json
from unittest.mock import Mock

import pytest

from apps.core.middleware import MAX_BODY_BYTES

pytestmark = pytest.mark.unit


@pytest.mark.parametrize('path', ['/api/users/', '/api/refuges-proposals/', '/api/refuges/', '/admin/login/'])
@pytest.mark.parametrize('method', ['post', 'patch', 'delete'])
def test_un_cos_massa_gran_es_413(client, method, path):
    response = getattr(client, method)(path, b'x' * (MAX_BODY_BYTES + 1), content_type='application/json')
    assert response.status_code == 413
    assert set(response.json()) == {'error', 'message'}


def test_just_al_limit_passa(client):
    response = client.post('/api/users/', b'x' * MAX_BODY_BYTES, content_type='application/json')
    assert response.status_code == 401


@pytest.mark.parametrize('method, status', [('post', 413), ('put', 413), ('patch', 413), ('get', 401), ('delete', 401)])
def test_un_cos_sense_mida_declarada_es_413_sense_llegir_lo(client, method, status):
    """GET i DELETE passen: un proxy pot posar la capçalera sense cos, i Django no en llegeix cap."""
    body = Mock()
    response = getattr(client, method)('/api/users/', HTTP_TRANSFER_ENCODING='chunked', **{'wsgi.input': body})
    assert response.status_code == status
    body.read.assert_not_called()


@pytest.mark.parametrize('length', ['', 'abc', '-5', '9' * 5000])
def test_una_mida_que_no_es_pot_llegir_no_falla(client, length):
    assert client.post('/api/users/', {}, content_type='application/json', CONTENT_LENGTH=length).status_code == 401


def test_el_client_web_pot_llegir_l_error(client):
    response = client.post('/api/users/', b'x' * (MAX_BODY_BYTES + 1), content_type='application/json',
                           HTTP_ORIGIN='https://exemple.cat')
    assert response.status_code == 413 and 'Access-Control-Allow-Origin' in response


def test_la_peticio_valida_mes_gran_hi_cap():
    from apps.proposals.models import COMMENT_MAX_LENGTH
    from apps.proposals.serializers import DESCRIPTION_MAX_BYTES, MAX_LINKS, URL_MAX_LENGTH
    characters = DESCRIPTION_MAX_BYTES + MAX_LINKS * URL_MAX_LENGTH + COMMENT_MAX_LENGTH
    assert len(json.dumps('\x01' * characters)) < MAX_BODY_BYTES / 2
