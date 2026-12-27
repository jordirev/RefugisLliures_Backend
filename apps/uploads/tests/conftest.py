from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from apps.uploads.tests.helpers import R2Store, fake_get_url, make_refuge, make_user, upload_models


@pytest.fixture(autouse=True)
def r2store():
    store = R2Store()
    with patch('apps.uploads.media.r2_media_service.get_r2_client', return_value=store.client), \
            patch('apps.uploads.media.r2_media_service.presigned_get_url', fake_get_url):
        yield store


@pytest.fixture(autouse=True)
def moderation():
    check = MagicMock(return_value=None)
    with patch('apps.moderation.selectors.hash_match', check):
        yield SimpleNamespace(check=check)


@pytest.fixture
def UM():
    return upload_models()


@pytest.fixture
def services():
    from apps.uploads import services
    return services


@pytest.fixture
def world():
    for uid in ('u1', 'u2', 'u3', 'adm'):
        make_user(uid)
    return make_refuge(name='Refugi A'), make_refuge(name='Refugi B', lat=43.0)
