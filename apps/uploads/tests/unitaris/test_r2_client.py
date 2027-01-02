import logging
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from apps.uploads.media import r2_media_service
from apps.uploads.media.r2_config import get_r2_bucket_name, get_r2_client, presigned_get_url
from apps.uploads.tests.media_helpers import fake_r2_service

pytestmark = pytest.mark.unit

NETWORK_ERROR = EndpointConnectionError(endpoint_url='https://r2.test')
R2_ERROR = ClientError({'Error': {'Code': '500', 'Message': 'x'}}, 'op')


def test_el_client_es_comparteix_i_es_renova_si_canvia_la_configuracio(monkeypatch):
    client = get_r2_client()
    assert get_r2_client() is client
    monkeypatch.setenv('R2_ENDPOINT', 'https://altre.r2.test')
    assert get_r2_client() is not client


def test_configuracio_incompleta(monkeypatch):
    get_r2_client()
    monkeypatch.delenv('R2_BUCKET_NAME')
    with pytest.raises(ValueError):
        get_r2_client()


def test_una_crida_a_r2_sempre_acaba_abans_dels_30_s_del_worker():
    config = get_r2_client().meta.config
    assert config.retries['total_max_attempts'] * (config.connect_timeout + config.read_timeout) < 30


@pytest.mark.parametrize('key', ['refugis-lliures/1/a.webp', 'antiga/foto amb espais+i&símbols=~é.jpg'])
def test_l_enllac_signat_es_identic_al_de_boto3(key):
    def boto3_url():
        return get_r2_client().generate_presigned_url(
            'get_object', Params={'Bucket': get_r2_bucket_name(), 'Key': key}, ExpiresIn=3600)
    before, ours, after = boto3_url(), presigned_get_url(key, 3600), boto3_url()
    assert ours in (before, after)


@pytest.mark.parametrize('error', [NETWORK_ERROR, R2_ERROR], ids=['xarxa', 'r2'])
def test_delete_file_i_copy_object_retornen_false(error):
    service = fake_r2_service()
    service.client.delete_object.side_effect = error
    service.client.copy_object.side_effect = error
    assert service.delete_file('a') is False
    assert service.copy_object('a', 'b') is False


def test_delete_files_va_per_lots_de_1000():
    service = fake_r2_service()
    keys = [f'k/{i}' for i in range(2001)]
    assert service.delete_files(keys) == {'deleted': keys, 'failed': []}
    assert [len(c.kwargs['Delete']['Objects']) for c in service.client.delete_objects.call_args_list] == [1000, 1000, 1]
    service.client.delete_object.assert_not_called()


def test_delete_files_sense_claus_no_crida_r2():
    service = fake_r2_service()
    assert service.delete_files([]) == {'deleted': [], 'failed': []}
    service.client.delete_objects.assert_not_called()


def test_delete_files_informa_dels_errors_parcials():
    service = fake_r2_service()
    service.client.delete_objects.side_effect = None
    service.client.delete_objects.return_value = {'Errors': [{'Key': 'b', 'Code': 'InternalError'}]}
    assert service.delete_files(['a', 'b', 'c']) == {'deleted': ['a', 'c'], 'failed': ['b']}


@pytest.mark.parametrize('error', [NETWORK_ERROR, R2_ERROR], ids=['xarxa', 'r2'])
def test_delete_files_s_atura_al_primer_error_i_la_resta_son_fallides(error):
    service = fake_r2_service()
    keys = [f'k/{i}' for i in range(3000)]
    service.client.delete_objects.side_effect = [{}, error]
    assert service.delete_files(keys) == {'deleted': keys[:1000], 'failed': keys[1000:]}
    assert service.client.delete_objects.call_count == 2


@pytest.mark.parametrize('error', [NETWORK_ERROR, RuntimeError('inesperat')])
def test_delete_best_effort_mai_llanca_i_registra_els_orfes(error, caplog):
    service = fake_r2_service()
    service.client.delete_objects.side_effect = error
    with caplog.at_level(logging.WARNING):
        service.delete_best_effort(['k/orfe.webp'], 'miniatura')
    assert 'k/orfe.webp' in caplog.text and 'miniatura' in caplog.text


def test_presign_signa_amb_el_client_compartit_i_una_hora(monkeypatch):
    monkeypatch.setattr('apps.uploads.media.r2_media_service.presigned_get_url', presigned_get_url)
    with patch.object(r2_media_service, 'get_r2_client', get_r2_client):
        url = r2_media_service.presign('refugis-lliures/r/k.webp')
    assert '/test-bucket/refugis-lliures/r/k.webp?' in url and 'X-Amz-Expires=3600' in url


def test_presigner_dona_el_mateix_enllac_que_presign_i_exigeix_la_configuracio(monkeypatch):
    monkeypatch.setattr('apps.uploads.media.r2_media_service.presigned_get_url', presigned_get_url)
    monkeypatch.setattr('apps.uploads.media.r2_config.time.time', lambda: 1_798_891_200)
    with patch.object(r2_media_service, 'get_r2_client', get_r2_client):
        sign = r2_media_service.presigner()
        assert sign('k/é.webp') == r2_media_service.presign('k/é.webp')
        monkeypatch.delenv('R2_BUCKET_NAME')
        with pytest.raises(ValueError):
            r2_media_service.presigner()
