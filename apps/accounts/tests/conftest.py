"""Fixtures del domini usuaris (chunk 3)."""
from unittest.mock import MagicMock, patch

import pytest

from apps.accounts.tests.helpers import account_models, refuge_models


@pytest.fixture(autouse=True)
def r2():
    """Cap test toca R2: les URLs prefirmades són deterministes i `delete_file`/`delete_files` queden registrats.

    `r2.delete_file` és un `MagicMock` (es pot fer fallar amb `r2.delete_file.return_value = False`); les crides es
    llegeixen amb `r2.delete_file.call_args_list` (`call(key)`).
    """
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
def AM():
    """Mòdul `apps.accounts.models`."""
    return account_models()


@pytest.fixture
def RM():
    """Mòdul `apps.refuges.models`."""
    return refuge_models()
