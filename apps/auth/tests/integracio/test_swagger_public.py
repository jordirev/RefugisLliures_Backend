"""L'esquema de l'API és públic: el middleware no demana token a cap ruta de documentació."""
import pytest

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.integration]


@pytest.mark.parametrize('path', ['/swagger.json', '/swagger.yaml', '/swagger/', '/redoc/'])
def test_documentacio_sense_token(client, path):
    assert client.get(path).status_code == 200
