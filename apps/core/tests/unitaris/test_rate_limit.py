from unittest.mock import Mock, patch

import pytest
import requests
from django.test import Client, RequestFactory, override_settings
from django.urls import URLPattern, get_resolver

from apps.core import rate_limit
from apps.core.rate_limit import BUCKETS, ROUTES, Bucket, Charge, bucket_for, client_ip

pytestmark = pytest.mark.unit

@pytest.fixture
def clock():
    with patch.object(rate_limit.time, 'time', return_value=1_800_000_000.0) as mocked:
        yield mocked


def _reply(*result):
    return Mock(json=Mock(return_value={'result': [result[0], *map(str, result[1:])]}))


def take(key, bucket, cost=1):
    rejection = rate_limit.take([Charge(key, bucket, cost)], 'bloqueig')
    return rejection.seconds if rejection else 0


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
        assert _drain('k', bucket) == 1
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

    def test_moltes_ip_no_fan_oblidar_un_cubell_buit(self, clock):
        with patch.object(rate_limit, '_MAX_LOCAL_KEYS', 20):
            _drain('buit', Bucket(5, 10))
            for i in range(200):
                take(f'k{i}', Bucket(5, 10))
            assert take('buit', Bucket(5, 10)) > 0

    def test_gasta_de_tots_els_cubells_o_de_cap(self, clock):
        small, big = Charge('petit', Bucket(1, 10)), Charge('gran', Bucket(3, 10))
        assert rate_limit.take([big, small], 'b') is None
        assert rate_limit.take([big, small], 'b').charge == small
        assert _drain('gran', Bucket(3, 10)) == 2

    def test_una_peticio_pot_costar_mes_d_una_fitxa(self, clock):
        bucket = Bucket(10, 5)
        assert take('k', bucket, 8) == 0
        assert take('k', bucket, 4) == 10
        assert take('k', bucket, 2) == 0


class TestUpstash:
    @pytest.fixture(autouse=True)
    def _configurat(self, settings):
        settings.UPSTASH_REDIS_REST_URL, settings.UPSTASH_REDIS_REST_TOKEN = 'https://exemple.upstash.io', 't'

    def test_mana_la_resposta_d_upstash(self, clock):
        now = 1_800_000_000_000
        with patch.object(requests.Session, 'post', return_value=_reply(1, now + 50_000)):
            assert take('k', Bucket(5, 10)) == 10

    def test_un_cubell_buit_no_gasta_mes_comandes(self, clock):
        now = 1_800_000_000_000
        with patch.object(requests.Session, 'post', return_value=_reply(0, now + 50_000)) as post:
            assert take('k', Bucket(5, 10)) == 0
            assert take('k', Bucket(5, 10)) == 10
            assert post.call_count == 1

    def test_un_bloqueig_es_torna_a_mirar_cada_minut(self, clock):
        until = 1_800_003_600_000
        with patch.object(requests.Session, 'post', return_value=_reply(-1, until)) as post:
            assert [take('k', Bucket(5, 10)) for _ in range(5)] == [3600] * 5
            assert post.call_count == 1
            clock.return_value += 61
            post.return_value = _reply(0, until)
            assert take('k', Bucket(5, 10_000)) == 0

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
        assert rate_limit.SHARED_BY_IP <= set(BUCKETS)
        assert {name for _, name in rate_limit.NEVER_BLOCKED} <= known

    def test_una_ruta_nova_tambe_queda_limitada(self):
        assert bucket_for('GET', 'nova') == 'read'
        assert bucket_for('HEAD', 'refugi_lliure_collection') == 'catalog'
        assert bucket_for('DELETE', 'nova') == 'write'


@pytest.fixture
def small():
    with patch.dict(BUCKETS, {'health': Bucket(2, 10), 'signup': Bucket(2, 10), 'read': Bucket(2, 10)}), \
            patch('apps.health.views.check_database', return_value=True):
        yield


def _middleware(method, url_name, uid=None, role=None, ip='203.0.113.7', path='/'):
    request = getattr(RequestFactory(), method.lower())(path, REMOTE_ADDR=ip)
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
            begin.assert_not_called()
        assert response.status_code == 429
        assert response['Retry-After'] == '10'
        body = response.json()
        assert (body['error'], body['code'], body['retry_after']) == ('rate_limited', 'rate_limited', 10)

    def test_un_token_dolent_i_una_ruta_inexistent_tambe_compten(self, clock):
        with patch.object(rate_limit, 'IP_GATE', Bucket(3, 10)):
            codes = [Client().get(path, HTTP_AUTHORIZATION='Bearer x').status_code
                     for path in ('/api/doubts/', '/no-existeix', '/api/doubts/', '/no-existeix')]
        assert codes == [401, 401, 401, 429]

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


class TestUsuarisDeCop:
    """Demanar N usuaris de cop ha de gastar el mateix que demanar-los un a un: si no, seria més fàcil recórrer-los."""

    def _lookup(self, n, uid='anna', ip='203.0.113.7', method='GET', role=None):
        path = '/?uids=' + ','.join(f'x{i}' for i in range(n))
        response = _middleware(method, 'users_collection', uid, role, ip, path)
        return response.status_code if response else 200

    @pytest.mark.parametrize('method', ['GET', 'HEAD'])
    def test_cada_uid_gasta_una_lectura(self, clock, method):
        assert [self._lookup(50, method=method) for _ in range(7)] == [200] * 6 + [429]
        clock.return_value += 5
        assert [self._lookup(10), self._lookup(1)] == [200, 429]

    def test_comparteix_el_cubell_amb_la_ruta_individual(self, clock):
        assert [self._lookup(50) for _ in range(5)] == [200] * 5
        assert _hammer(51, 'GET', 'user_detail', 'anna') == [200] * 50 + [429]

    def test_tambe_gasta_el_total_del_compte(self, clock):
        with patch.object(rate_limit, 'TOTAL', Bucket(60, 1000)):
            assert [self._lookup(50), self._lookup(50), self._lookup(10)] == [200, 429, 200]

    def test_molts_comptes_d_una_ip_gasten_el_cubell_de_la_ip(self, clock, audited):
        with patch.object(rate_limit, 'IP_GATE', Bucket(98, 10)):
            codes = [self._lookup(50, uid=f'u{i}') for i in range(3)]
            assert codes == [200, 200, 429]
            assert self._lookup(50, uid='u9', ip='198.51.100.1') == 200

    def test_massa_uids_es_cobren_com_el_maxim_i_la_vista_els_rebutja(self, clock):
        assert [self._lookup(5000) for _ in range(7)] == [200] * 6 + [429]

    def test_sense_uids_o_en_crear_el_perfil_val_u(self, clock):
        assert _hammer(301, 'GET', 'users_collection', 'anna') == [200] * 300 + [429]
        assert [_middleware('POST', 'users_collection', 'anna', path='/?uids=' + ',' * 49) for _ in range(20)] == \
            [None] * 20


def _hammer(times, *args, **kwargs):
    responses = [_middleware(*args, **kwargs) for _ in range(times)]
    return [response.status_code if response else 200 for response in responses]


@pytest.fixture
def audited():
    with patch.object(rate_limit, '_audit_block') as mocked:
        yield mocked


class TestBloqueig:
    def test_qui_no_espera_queda_bloquejat(self, small, clock, audited):
        codes = _hammer(303, 'GET', 'x', 'bot')
        assert (codes.count(200), codes.count(429), codes[-1]) == (2, 300, 403)
        audited.assert_called_once_with('bot', {'hours': 1, 'count': 1, 'bucket': 'read'})
        clock.return_value += 3601
        assert _middleware('GET', 'x', 'bot') is None

    def test_la_resposta_diu_fins_quan(self, small, clock, audited):
        _hammer(302, 'GET', 'x', 'bot')
        response = _middleware('GET', 'x', 'bot')
        assert (response.status_code, response['Retry-After']) == (403, '3600')
        assert b'"code": "temporarily_blocked"' in response.content

    def test_bloquejat_es_a_tot_arreu_menys_esborrar_el_compte(self, small, clock, audited):
        _hammer(302, 'GET', 'x', 'bot')
        assert _middleware('POST', 'doubt_list', 'bot').status_code == 403
        assert _middleware('GET', 'x', 'bot', ip='198.51.100.1').status_code == 403
        assert _middleware('DELETE', 'user_detail', 'bot') is None
        assert _middleware('GET', 'x', 'anna') is None

    def test_repartir_els_rebuigs_en_el_temps_no_bloqueja(self, small, clock, audited):
        for _ in range(10):
            assert 403 not in _hammer(100, 'GET', 'x', 'pesat')
            clock.return_value += 601

    def test_un_rebuig_en_pujar_fotos_pesa_mes(self, clock, audited):
        codes = _hammer(100, 'POST', 'media_upload_intents', 'bot')
        assert (codes.count(200), codes.count(429)) == (20, 60)

    def test_una_ip_necessita_tres_vegades_mes(self, small, clock, audited):
        assert 403 not in _hammer(901, 'GET', 'x')
        assert _hammer(2, 'GET', 'x')[-1] == 403
        assert _middleware('GET', 'x', 'anna') is None

    def test_un_admin_no_es_bloqueja_mai(self, small, clock, audited):
        assert 403 not in _hammer(500, 'GET', 'x', 'adm', 'admin')

    def test_moltes_peticions_lentes_tambe_buiden_el_total(self, clock, audited):
        with patch.object(rate_limit, 'TOTAL', Bucket(5, 1000)):
            codes = []
            for _ in range(8):
                codes += _hammer(1, 'GET', 'x', 'formiga')
                clock.return_value += 10
        assert codes == [200] * 5 + [429] * 3


class TestMoltsComptesIMoltesIp:
    def test_molts_comptes_d_una_ip_comparteixen_les_operacions_cares(self, clock, audited):
        codes = [_hammer(10, 'GET', 'refugi_lliure_collection', f'u{i}') for i in range(11)]
        assert codes[:10] == [[200] * 10] * 10 and codes[10] == [429] * 10
        assert _middleware('GET', 'refugi_lliure_collection', 'u11', ip='198.51.100.1') is None

    def test_un_atac_repartit_atura_l_anonim_pero_no_qui_te_sessio(self, clock, audited, caplog):
        def anonymous(i):
            return _middleware('GET', 'refugi_lliure_collection', ip=f'10.0.{i // 250}.{i % 250}')
        assert all(anonymous(i) is None for i in range(300))
        assert anonymous(301).status_code == anonymous(302).status_code == 429
        assert _middleware('GET', 'refugi_lliure_collection', 'anna') is None
        assert _middleware('GET', 'refugi_lliure_detail', ip='10.9.9.9') is None
        assert caplog.text.count('Possible atac repartit') == 1

    def test_el_monitoratge_no_compta_com_a_atac(self, clock):
        with patch.object(rate_limit, 'ANONYMOUS', Bucket(1, 10)):
            assert _middleware('GET', 'x') is None and _middleware('GET', 'x').status_code == 429
            assert _middleware('GET', 'health_check') is None


class TestFotos:
    def _charge(self, types, uid='anna', role=None):
        request = RequestFactory().post('/', REMOTE_ADDR='203.0.113.7')
        request.user_uid, request.user_claims = uid, {'role': role}
        response = rate_limit.charge_photos(request, types)
        return response.status_code if response else 200

    def test_compten_els_fitxers_i_un_video_en_val_deu(self, clock):
        assert [self._charge(['image/jpeg'] * 10) for _ in range(19)] == [200] * 19
        assert self._charge(['video/mp4'] * 2) == 429
        assert self._charge(['video/mp4']) == 200
        assert self._charge(['image/jpeg']) == 429
        clock.return_value += 300
        assert self._charge(['image/jpeg']) == 200

    def test_un_admin_pot_importar_fotos(self, clock):
        assert {self._charge(['video/mp4'] * 10, 'adm', 'admin') for _ in range(20)} == {200}

    def test_qui_insisteix_en_pujar_fotos_queda_bloquejat(self, clock, audited):
        codes = [self._charge(['video/mp4'] * 10) for _ in range(63)]
        assert (codes.count(200), codes.count(429), codes[-1]) == (2, 60, 403)
        audited.assert_called_once_with('anna', {'hours': 1, 'count': 1, 'bucket': 'photos'})

    def test_apagat_no_gasta_res(self, clock, settings):
        settings.RATE_LIMIT_ENABLED = False
        assert {self._charge(['video/mp4'] * 10) for _ in range(5)} == {200}


class TestEstatDelBloqueig:
    def test_tres_comptes_bloquejats_bloquegen_la_ip(self, clock, audited):
        with patch.object(rate_limit, '_upstash', side_effect=[1, 3, 1]):
            rate_limit._block_user('c', '203.0.113.7', 'read')
        assert _middleware('GET', 'x').status_code == 403
        assert _middleware('POST', 'users_collection', 'nou').status_code == 403
        assert _middleware('GET', 'x', 'anna') is None

    def test_un_error_de_la_bd_no_impedeix_bloquejar(self, clock, caplog):
        with patch('apps.core.rls.system_context', side_effect=RuntimeError('secret')):
            rate_limit._block_user('bot', '203.0.113.7', 'read')
        assert _middleware('GET', 'x', 'bot').status_code == 403
        assert 'auditoria (RuntimeError)' in caplog.text and 'secret' not in caplog.text

    def test_si_upstash_cau_un_bloqueig_conegut_es_mante(self, clock, audited):
        rate_limit._block('uid:bot')
        clock.return_value += 61
        assert _middleware('GET', 'x', 'bot').status_code == 403

    def test_sense_upstash_no_es_pot_saber_qui_hi_ha(self):
        assert rate_limit.blocked_until([]) == {}
        with pytest.raises(rate_limit.UpstashUnavailable):
            rate_limit.blocked_until(['a'])
