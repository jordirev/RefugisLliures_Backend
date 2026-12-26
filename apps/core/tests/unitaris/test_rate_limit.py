"""Límit de peticions: el cubell, la caiguda d'Upstash, la identitat i la resposta 429."""
from unittest.mock import Mock, patch

import pytest
import requests
from django.test import Client, RequestFactory, override_settings
from django.urls import URLPattern, get_resolver

from apps.core import rate_limit
from apps.core.rate_limit import BUCKETS, ROUTES, Bucket, bucket_for, client_ip, take

pytestmark = pytest.mark.unit

@pytest.fixture
def clock():
    with patch.object(rate_limit.time, 'time', return_value=1_800_000_000.0) as mocked:
        yield mocked


def _reply(allowed, full_at):
    return Mock(json=Mock(return_value={'result': [allowed, str(full_at)]}))


def _drain(key, bucket):
    count = 0
    while not take(key, bucket):
        count += 1
    return count


class TestCubell:
    def test_deixa_passar_la_capacitat_i_despres_rebutja(self, clock):
        assert _drain('k', Bucket(5, 10)) == 5
        assert take('k', Bucket(5, 10)) == 10

    def test_es_reomple_de_mica_en_mica(self, clock):
        bucket = Bucket(5, 10)
        _drain('k', bucket)
        clock.return_value += 9
        assert take('k', bucket) == 1
        clock.return_value += 1
        assert _drain('k', bucket) == 1             # una sola fitxa, no les cinc
        clock.return_value += 25
        assert _drain('k', bucket) == 2

    def test_mai_acumula_mes_que_la_capacitat(self, clock):
        bucket = Bucket(3, 10)
        _drain('k', bucket)
        clock.return_value += 100_000
        assert _drain('k', bucket) == 3

    def test_cada_clau_te_el_seu_cubell(self, clock):
        _drain('a', Bucket(2, 10))
        assert take('b', Bucket(2, 10)) == 0

    def test_la_memoria_no_creix_sense_limit(self, clock):
        with patch.object(rate_limit, '_MAX_LOCAL_KEYS', 3):
            for i in range(10):
                take(f'k{i}', Bucket(2, 10))
        assert len(rate_limit._local) <= 3


class TestUpstash:
    @pytest.fixture(autouse=True)
    def _configurat(self, settings):
        settings.UPSTASH_REDIS_REST_URL, settings.UPSTASH_REDIS_REST_TOKEN = 'https://exemple.upstash.io', 't'

    def test_mana_la_resposta_d_upstash(self, clock):
        now = 1_800_000_000_000
        with patch.object(requests.Session, 'post', return_value=_reply(0, now + 50_000)):
            assert take('k', Bucket(5, 10)) == 10       # un altre procés ja l'havia buidat

    def test_un_cubell_buit_no_gasta_mes_comandes(self, clock):
        now = 1_800_000_000_000
        with patch.object(requests.Session, 'post', return_value=_reply(1, now + 50_000)) as post:
            assert take('k', Bucket(5, 10)) == 0
            assert take('k', Bucket(5, 10)) == 10
            assert post.call_count == 1

    @pytest.mark.parametrize('failure', [
        {'side_effect': requests.ConnectionError()},
        {'side_effect': requests.Timeout()},
        {'return_value': Mock(raise_for_status=Mock(side_effect=requests.HTTPError()))},
        {'return_value': Mock(json=Mock(return_value={'error': 'ERR max requests limit exceeded'}))},
    ])
    def test_si_falla_compta_en_memoria_i_el_deixa_reposar(self, clock, failure):
        with patch.object(requests.Session, 'post', **failure) as post:
            assert _drain('k', Bucket(5, 10)) == 5
            assert post.call_count == 1

    def test_el_log_no_porta_l_adreca_ni_el_token(self, clock, caplog):
        error = requests.ConnectionError('https://exemple.upstash.io token-secret')
        with patch.object(requests.Session, 'post', side_effect=error):
            take('k', Bucket(5, 10))
        assert 'Upstash no disponible' in caplog.text
        assert 'exemple' not in caplog.text and 'token-secret' not in caplog.text

    def test_no_envia_ni_la_ip_ni_l_uid(self):
        for identity in ('ip:203.0.113.7', 'uid:abc123'):
            assert identity.split(':')[1] not in rate_limit._key('read', identity)


class TestIdentitat:
    def _ip(self, **meta):
        return client_ip(RequestFactory().get('/', **meta))

    def test_no_es_refia_de_x_forwarded_for(self):
        assert self._ip(HTTP_X_FORWARDED_FOR='1.1.1.1', REMOTE_ADDR='203.0.113.7') == '203.0.113.7'

    @override_settings(RATE_LIMIT_IP_HEADER='HTTP_CF_CONNECTING_IP')
    def test_capcalera_de_l_allotjament(self):
        assert self._ip(HTTP_CF_CONNECTING_IP='198.51.100.1', REMOTE_ADDR='10.0.0.1') == '198.51.100.1'
        assert self._ip(REMOTE_ADDR='10.0.0.1') == '10.0.0.1'

    def test_una_linia_ipv6_es_un_sol_client(self):
        assert self._ip(REMOTE_ADDR='2001:db8:1:2::a') == self._ip(REMOTE_ADDR='2001:db8:1:2:ffff::b')
        assert self._ip(REMOTE_ADDR='::ffff:203.0.113.7') == '203.0.113.7'

    def test_ip_illegible(self):
        assert self._ip(REMOTE_ADDR='x') == 'desconeguda'


class TestRutes:
    def test_les_rutes_i_els_cubells_existeixen(self):
        def names(patterns):
            for p in patterns:
                if isinstance(p, URLPattern):
                    yield p.name
                else:
                    yield from names(p.url_patterns)
        known = set(names(get_resolver().url_patterns))
        assert {name for _, name in ROUTES} <= known
        assert set(ROUTES.values()) | {'read', 'write'} == set(BUCKETS)

    def test_una_ruta_nova_tambe_queda_limitada(self):
        assert bucket_for('GET', 'nova') == 'read'
        assert bucket_for('HEAD', 'refugi_lliure_collection') == 'catalog'
        assert bucket_for('DELETE', 'nova') == 'write'


@pytest.fixture
def small():
    with patch.dict(BUCKETS, {'health': Bucket(2, 10), 'signup': Bucket(2, 10), 'read': Bucket(2, 10)}), \
            patch('apps.health.views.check_database', return_value=True):
        yield


def _middleware(method, url_name, uid=None, role=None, ip='203.0.113.7'):
    request = getattr(RequestFactory(), method.lower())('/', REMOTE_ADDR=ip)
    request.resolver_match = Mock(url_name=url_name)
    if uid:
        request.user_uid, request.user_claims = uid, {'role': role}
    return rate_limit.RateLimitMiddleware(Mock()).process_view(request, None, (), {})


class TestPeticio:
    def test_resposta_429(self, small, clock):
        with patch('django.db.transaction.Atomic.__enter__') as begin, patch('django.db.transaction.Atomic.__exit__',
                                                                           return_value=None):
            for _ in range(2):
                Client().get('/api/health/')
            begin.reset_mock()
            response = Client().get('/api/health/')
            begin.assert_not_called()                   # no obre cap transacció
        assert response.status_code == 429
        assert response['Retry-After'] == '10'
        body = response.json()
        assert (body['error'], body['code'], body['retry_after']) == ('rate_limited', 'rate_limited', 10)

    def test_dos_usuaris_de_la_mateixa_ip_no_es_molesten(self, small, clock):
        assert [_middleware('GET', 'x', 'anna') for _ in range(2)] == [None, None]
        assert _middleware('GET', 'x', 'anna').status_code == 429
        assert _middleware('GET', 'x', 'biel') is None

    def test_l_alta_es_limita_per_ip_encara_que_canvii_l_uid(self, small, clock):
        assert [_middleware('POST', 'users_collection', f'u{i}') for i in range(2)] == [None, None]
        assert _middleware('POST', 'users_collection', 'u3').status_code == 429
        assert _middleware('POST', 'users_collection', 'u3', ip='203.0.113.8') is None

    def test_un_admin_te_cinc_vegades_mes(self, small, clock):
        assert [_middleware('GET', 'x', 'adm', 'admin') for _ in range(10)] == [None] * 10
        assert _middleware('GET', 'x', 'adm', 'admin').status_code == 429

    def test_el_preflight_no_compta(self, small, clock):
        for _ in range(5):
            assert _middleware('OPTIONS', 'x') is None

    @override_settings(RATE_LIMIT_ENABLED=False)
    def test_es_pot_apagar(self, small, clock):
        for _ in range(5):
            assert _middleware('GET', 'x') is None
