from unittest.mock import MagicMock, patch

import pytest

from apps.experiences.tests.helpers import experience_models, make_refuge, make_user


@pytest.fixture(autouse=True)
def r2():
    from apps.uploads.media.r2_media_service import R2MediaService
    mocks = MagicMock()
    mocks.delete_file = MagicMock(return_value=True)
    mocks.delete_files = MagicMock(side_effect=lambda keys: {'deleted': list(keys), 'failed': []})
    with patch.object(R2MediaService, 'generate_presigned_url',
                      lambda self, key, expiration=3600: f'https://r2.test/{key}?sig=1'), \
            patch.object(R2MediaService, 'delete_file', mocks.delete_file), \
            patch.object(R2MediaService, 'delete_files', mocks.delete_files):
        yield mocks


@pytest.fixture
def EM():
    return experience_models()


@pytest.fixture
def RM():
    from apps.refuges import models
    return models


@pytest.fixture
def selectors():
    from apps.experiences import selectors
    return selectors


@pytest.fixture
def services():
    from apps.experiences import services
    return services


@pytest.fixture
def world():
    for uid in ('u1', 'u2', 'u3', 'adm'):
        make_user(uid)
    return make_refuge(name='Refugi A'), make_refuge(name='Refugi B', lat=43.0)
