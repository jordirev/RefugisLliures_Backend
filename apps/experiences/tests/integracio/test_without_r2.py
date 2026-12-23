"""Les experiències sense fotos no necessiten R2: sense `R2_*` configurades es llisten, s'editen i s'esborren."""
from unittest.mock import patch

import pytest

from apps.experiences.tests.helpers import (
    api_delete, api_get, api_patch, exp_ids, exp_url, list_url, make_experience, user_claims)

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]


def test_llistar_editar_i_esborrar_sense_fotos(client, world):
    experience = make_experience(world[0], 'u1')
    claims = user_claims('u1')
    with patch('apps.uploads.media.r2_media_service.get_r2_client', side_effect=ValueError('incomplete')):
        assert api_get(client, list_url(world[0].pk), claims).status_code == 200
        assert api_patch(client, exp_url(experience), claims, {'comment': 'nou'}).status_code == 200
        assert api_delete(client, exp_url(experience), claims).status_code == 200
    assert exp_ids() == []
