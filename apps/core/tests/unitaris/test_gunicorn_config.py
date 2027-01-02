import datetime
import gc
import os
import runpy
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import pytest
from django.conf import settings

pytestmark = pytest.mark.unit
UID = 'Xk3PqLm9ZaBcDeFgHiJkLmNoPq12'
UUID = '019f0000-aaaa-7bbb-8ccc-0123456789ab'


@pytest.fixture
def config(monkeypatch):
    if os.name == 'nt':
        for name in ('fcntl', 'grp', 'pwd'):
            monkeypatch.setitem(sys.modules, name, ModuleType(name))
    yield runpy.run_path(str(settings.BASE_DIR / 'gunicorn.conf.py'))
    gc.enable()


@pytest.mark.parametrize('path, masked', [
    (f'/api/users/{UID}/', '/api/users/*/'),
    ('/api/users/anna/visits/', '/api/users/*/visits/'),
    (f'/api/users/{UID}/favorite-refuges/{UUID}/', '/api/users/*/favorite-refuges/*/'),
    (f'/api/renovations/{UUID}/participants/anna/', '/api/renovations/*/participants/*/'),
    (f'/api/refuges/{UUID}/media/refugis-lliures/{UUID}/{UID}-1.webp/', '/api/refuges/*/media/refugis-lliures/*/*/'),
    (f'/api/refuges/{UUID}/visits/2026-11-02/', '/api/refuges/*/visits/*/'),
    ('/api/x\nGET /fals/', '/api/*/fals/'),
    ('/api/refuges-proposals/', '/api/refuges-proposals/'), ('/swagger.json', '/swagger.json'), ('/', '/'),
    ('/api/users/', '/api/users/'),
])
def test_el_cami_no_porta_identificadors(config, path, masked):
    assert config['mask_path'](path) == masked


def _access_line(config, response, environ, milliseconds):
    logger = config['logger_class'].__new__(config['logger_class'])
    atoms = logger.atoms(response, SimpleNamespace(headers=[]), environ, datetime.timedelta(milliseconds=milliseconds))
    return (config['access_log_format'] % atoms).split('] ')[1]


def test_la_linia_nomes_te_metode_cami_estat_mida_i_temps(config):
    environ = {'REQUEST_METHOD': 'GET', 'RAW_URI': f'/api/users/{UID}/?lat=42.1', 'PATH_INFO': f'/api/users/{UID}/',
               'QUERY_STRING': 'lat=42.1', 'SERVER_PROTOCOL': 'HTTP/1.1', 'REMOTE_ADDR': '203.0.113.7',
               'HTTP_REFERER': 'https://exemple.cat/secret', 'HTTP_USER_AGENT': 'Navegador'}
    response = SimpleNamespace(status='200 OK', sent=321, headers=[])
    assert _access_line(config, response, environ, 45) == 'GET /api/users/*/ 200 321 45ms'


def test_una_peticio_mal_formada_no_tomba_el_worker(config):
    """Amb dues `Content-Length`, gunicorn registra un 400 amb un `environ` sense `PATH_INFO`, fora de cap `try`."""
    environ = {'REQUEST_METHOD': 'POST', 'RAW_URI': f'/api/users/{UID}/', 'SERVER_PROTOCOL': 'HTTP/1.1'}
    assert _access_line(config, SimpleNamespace(status='400', headers=[]), environ, 0) == 'POST - 400 - 0ms'


def test_el_recollector_de_memoria_nomes_s_atura_mentre_s_arrenca(config):
    assert not gc.isenabled()
    with patch('gc.freeze'):
        config['when_ready'](None)
    assert gc.isenabled()
