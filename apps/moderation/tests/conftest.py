from unittest.mock import patch

import pytest

from apps.moderation.tests.helpers import R2Store, make_refuge, make_user
from apps.uploads.tests.helpers import fake_get_url


@pytest.fixture(autouse=True)
def r2store():
    store = R2Store()
    with patch('apps.uploads.media.r2_media_service.get_r2_client', return_value=store.client), \
            patch('apps.uploads.media.r2_media_service.presigned_get_url', fake_get_url):
        yield store


@pytest.fixture
def MM():
    from apps.moderation import models
    return models


@pytest.fixture
def selectors():
    from apps.moderation import selectors
    return selectors


@pytest.fixture
def services():
    from apps.moderation import services
    return services


@pytest.fixture
def world():
    for uid in ('u1', 'u2', 'u3', 'u4', 'u5', 'adm', 'adm2'):
        make_user(uid)
    return make_refuge(name='Refugi A'), make_refuge(name='Refugi B', lat=43.0)
