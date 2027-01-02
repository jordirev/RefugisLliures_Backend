import datetime as real_datetime
import random
from types import SimpleNamespace
from unittest.mock import patch

import botocore.auth
import pytest

from apps.uploads.media import r2_config
from apps.uploads.media.r2_config import get_r2_bucket_name, get_r2_client, presigned_get_url

pytestmark = pytest.mark.unit

NOON = 1_798_891_200
ENDPOINTS = ['https://test.r2.cloudflarestorage.com', 'http://127.0.0.1:9010', 'https://h:443', 'http://h:80',
             'https://[::1]:9000', 'https://Compte.R2.test/prefix', 'https://h/a%20b', 'https://h/']
KEYS = ['refugis-lliures/1/a.webp', 'antiga/foto amb espais+i&símbols=~é.jpg', '', '/', '//a', 'a//b/../c/./d', 'x?y=1#z',
        '100%', '%2F', 'a%20b', "cometes'\"<>", 'salt\nde\tlínia', '山小屋/🏔️.webp', 'e\u0301', 'a;b,c:d@e!$*()',
        'nul\0', '\u2028', 'k' * 1024]


@pytest.fixture
def clock():
    state = SimpleNamespace(now=NOON)

    class Frozen(real_datetime.datetime):
        @classmethod
        def utcnow(cls):
            return cls.fromtimestamp(state.now, real_datetime.timezone.utc).replace(tzinfo=None)

    with patch.object(botocore.auth, 'datetime', SimpleNamespace(datetime=Frozen)), \
            patch.object(r2_config.time, 'time', lambda: state.now):
        r2_config._path_signer.cache_clear()
        yield state
    r2_config._path_signer.cache_clear()


@pytest.fixture
def no_botocore_fallback():
    with patch.object(r2_config, '_botocore_get_url', side_effect=AssertionError('no ha de tornar a botocore')):
        yield


def boto3_url(key, expiration=3600):
    return get_r2_client().generate_presigned_url(
        'get_object', Params={'Bucket': get_r2_bucket_name(), 'Key': key}, ExpiresIn=expiration)


@pytest.mark.parametrize('endpoint', ENDPOINTS[:5])
@pytest.mark.parametrize('key', [k for k in KEYS if k and not k.startswith('/')])
def test_identica_a_la_de_boto3(clock, monkeypatch, endpoint, key):
    monkeypatch.setenv('R2_ENDPOINT', endpoint)
    assert presigned_get_url(key, 3600) == boto3_url(key)


@pytest.mark.parametrize('endpoint', ENDPOINTS)
def test_identica_al_signador_de_botocore_per_a_qualsevol_clau(clock, monkeypatch, endpoint):
    monkeypatch.setenv('R2_ENDPOINT', endpoint)
    rnd = random.Random(7)
    keys = KEYS + [''.join(chr(rnd.choice((rnd.randrange(0x80), rnd.randrange(0x80, 0xD800), rnd.randrange(0x10000, 0x10FFFF))))
                           for _ in range(rnd.randrange(1, 40))) for _ in range(300)]
    for key in keys:
        assert presigned_get_url(key, 3600) == r2_config._botocore_get_url(key, 3600)


@pytest.mark.parametrize('expiration', [1, 600, 3600, 604800, 3600.0, '3600'])
def test_cada_expiracio_te_la_seva_signatura(clock, expiration):
    presigned_get_url('k', 3600)
    assert presigned_get_url('k', expiration) == r2_config._botocore_get_url('k', expiration)
    assert f'X-Amz-Expires={expiration}&' in presigned_get_url('k', expiration)


def test_la_configuracio_i_el_rellotge_que_canvien_es_noten_de_seguida(clock, monkeypatch):
    seen = {presigned_get_url('k', 3600)}
    for name, value in [('R2_ACCESS_KEY_ID', 'nova/clau+='), ('R2_SECRET_ACCESS_KEY', 'sécret nou'),
                        ('R2_BUCKET_NAME', 'altre-bucket'), ('R2_ENDPOINT', 'https://altre.test')]:
        monkeypatch.setenv(name, value)
        url = presigned_get_url('k', 3600)
        assert url == boto3_url('k') == r2_config._botocore_get_url('k', 3600)
        seen.add(url)
    for now in (NOON + 1, NOON + 86400):
        clock.now = now
        url = presigned_get_url('k', 3600)
        assert url == r2_config._botocore_get_url('k', 3600)
        seen.add(url)
    assert len(seen) == 7


def test_el_cami_habitual_no_torna_a_botocore(clock, no_botocore_fallback):
    for key in KEYS:
        assert '&X-Amz-Signature=' in presigned_get_url(key, 3600)


@pytest.mark.parametrize('name, value', [
    ('R2_ENDPOINT', 'HTTPS://h'), ('R2_ENDPOINT', 'https://h?a=1'), ('R2_ENDPOINT', 'https://h#f'),
    ('R2_BUCKET_NAME', 'b?x=1'), ('R2_BUCKET_NAME', 'b#x'), ('R2_BUCKET_NAME', 'b\nx')])
def test_una_configuracio_que_botocore_reescriu_la_signa_botocore(clock, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with patch.object(r2_config, '_botocore_get_url', wraps=r2_config._botocore_get_url) as botocore_url:
        assert presigned_get_url('a/é.webp', 3600) == botocore_url('a/é.webp', 3600)
        assert botocore_url.call_count == 2


def test_si_botocore_canvies_l_algorisme_es_faria_servir_el_seu(clock):
    with patch.object(botocore.auth.S3SigV4QueryAuth, 'signature', lambda *_: 'nova'):
        assert presigned_get_url('k', 3600).endswith('X-Amz-Signature=nova')


@pytest.mark.parametrize('env', [{'R2_ACCESS_KEY_ID': None, 'R2_SECRET_ACCESS_KEY': None}, {'R2_ENDPOINT': ''}])
def test_una_configuracio_incompleta_falla_com_sempre(clock, monkeypatch, env):
    for name, value in env.items():
        monkeypatch.delenv(name) if value is None else monkeypatch.setenv(name, value)
    with pytest.raises(Exception) as theirs:
        r2_config._botocore_get_url('k', 3600)
    with pytest.raises(theirs.type):
        presigned_get_url('k', 3600)
