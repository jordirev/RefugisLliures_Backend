"""El `/admin/` de Django no té cap usuari propi: un token de l'API no hi dona accés, ni el d'un admin."""
from unittest.mock import patch

import pytest

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.integration]


@pytest.mark.parametrize('claims', [{'uid': 'u1'}, {'uid': 'u1', 'role': 'admin'}])
def test_un_token_de_l_api_no_dona_acces_a_l_admin(client, claims):
    with patch('apps.auth.middleware.auth.verify_id_token', return_value=claims):
        response = client.get('/admin/', headers={'Authorization': 'Bearer x'})
    assert response.status_code == 302 and response.url.startswith('/admin/login/')
