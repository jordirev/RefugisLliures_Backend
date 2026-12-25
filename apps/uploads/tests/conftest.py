"""Fixtures del domini pujades (chunk 7)."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from apps.uploads.tests.helpers import R2Store, fake_get_url, make_refuge, make_user, upload_models


@pytest.fixture(autouse=True)
def r2store():
    """Cap test toca R2: el client boto3 és un fals amb un diccionari com a bucket (`r2store.store`)."""
    store = R2Store()
    with patch('apps.uploads.media.r2_media_service.get_r2_client', return_value=store.client), \
            patch('apps.uploads.media.r2_media_service.presigned_get_url', fake_get_url):
        yield store


@pytest.fixture(autouse=True)
def moderation():
    """La moderació automàtica (`moderation.selectors.hash_match`) es mocka: per defecte no coincideix; es pot fer
    bloquejar amb `moderation.check.return_value = HashMatch(...)`. La denúncia, l'avís i l'auditoria del bloqueig són a
    PostgreSQL (`apps.moderation`) i es comproven contra la BD (els tests amb la llista de hashes real són a
    `apps/moderation/tests/integracio/test_upload_block.py`)."""
    check = MagicMock(return_value=None)
    with patch('apps.moderation.selectors.hash_match', check):
        yield SimpleNamespace(check=check)


@pytest.fixture
def UM():
    """Mòdul `apps.uploads.models` (falla amb ModuleNotFoundError fins que l'implementador el creï)."""
    return upload_models()


@pytest.fixture
def services():
    from apps.uploads import services
    return services


@pytest.fixture
def world():
    """Usuaris `u1`, `u2`, `u3`, l'admin `adm` (amb perfil) i dos refugis. Retorna `(refuge_1, refuge_2)`."""
    for uid in ('u1', 'u2', 'u3', 'adm'):
        make_user(uid)
    return make_refuge(name='Refugi A'), make_refuge(name='Refugi B', lat=43.0)
