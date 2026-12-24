"""Esborrat d'un mitjà quan R2 falla només amb la miniatura."""
from unittest.mock import patch

import pytest
from botocore.exceptions import EndpointConnectionError

from apps.audit import services as audit
from apps.refuges.tests.helpers import api_delete, make_media, make_refuge, make_user, user_claims
from apps.uploads.media.r2_media_service import R2MediaService

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration]


def test_un_error_de_xarxa_amb_la_miniatura_no_es_un_500_i_l_esborrat_s_audita(client, _mock_audit_log):
    make_user('u1')
    refuge = make_refuge()
    key, thumb = (f'refugis-lliures/{refuge.pk}/{name}' for name in ('a.webp', 'a_thumb.webp'))
    make_media(refuge, 'u1', key=key, thumb_key=thumb)
    network_error = EndpointConnectionError(endpoint_url='https://r2.test')

    def delete_file(_self, deleted):
        if deleted == thumb:
            raise network_error
        return True

    with patch.object(R2MediaService, 'delete_file', delete_file), \
            patch.object(R2MediaService, 'delete_files', side_effect=network_error):
        response = api_delete(client, f'/api/refuges/{refuge.pk}/media/{key}/', user_claims('u1'))
    assert response.status_code == 200, response.content
    assert [c.args[1] for c in _mock_audit_log.call_args_list].count(audit.ACTION_MEDIA_DELETE) == 1
