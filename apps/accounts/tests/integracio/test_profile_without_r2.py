"""Un perfil sense avatar no necessita R2: sense `R2_*` configurades els endpoints d'usuari funcionen igual."""
from unittest.mock import patch

import pytest

from apps.accounts.tests.helpers import USERS, api_get, api_patch, api_post, make_avatar, make_user, url, user_claims

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]


@pytest.fixture(autouse=True)
def r2_sense_configurar():
    with patch('apps.uploads.media.r2_media_service.get_r2_client', side_effect=ValueError('incomplete')):
        yield


def test_crear_un_usuari(client):
    assert api_post(client, USERS, user_claims('n1'), {'username': 'Anna'}).status_code == 201


def test_llegir_i_editar_un_perfil_sense_avatar(client):
    make_user('u1')
    make_user('u2')
    assert api_get(client, url('u1'), user_claims('u1')).status_code == 200
    assert api_get(client, url('u1'), user_claims('u2')).status_code == 200
    assert api_patch(client, url('u1'), user_claims('u1'), {'username': 'Nou'}).status_code == 200


def test_amb_avatar_continua_sent_un_500(client):
    make_user('u1')
    make_avatar('u1')
    assert api_get(client, url('u1'), user_claims('u1')).status_code == 500
