"""
Ajustos de proxy de `settings.py`: `TRUST_PROXY_SSL_HEADER` (fiar-se de `X-Forwarded-Proto` darrere de Cloudflare
Tunnel o Cloud Run) i `CSRF_TRUSTED_ORIGINS`. Per defecte, cap dels dos s'activa (en local tot continua igual).

Cada cas importa `settings` en un subprocés amb un entorn controlat (valors inventats, cap credencial real).
"""
import json
import os
import subprocess
import sys

import pytest
from django.conf import settings

SNIPPET = ("import json, refugis_lliures.settings as s; "
           "print(json.dumps([getattr(s, 'SECURE_PROXY_SSL_HEADER', None), s.CSRF_TRUSTED_ORIGINS]))")


def _proxy_settings(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ('TRUST_PROXY_SSL_HEADER', 'CSRF_TRUSTED_ORIGINS')}
    env.update(extra)
    out = subprocess.run([sys.executable, '-c', SNIPPET], cwd=settings.BASE_DIR, env=env, capture_output=True,
                         text=True, timeout=120, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_per_defecte_no_es_fia_del_proxy_ni_afegeix_origens():
    assert _proxy_settings() == [None, []]


@pytest.mark.parametrize('value', ['True', 'true', '1'])
def test_trust_proxy_ssl_header_activa_x_forwarded_proto(value):
    header, _ = _proxy_settings(TRUST_PROXY_SSL_HEADER=value)
    assert header == ['HTTP_X_FORWARDED_PROTO', 'https']


@pytest.mark.parametrize('value', ['False', '0'])
def test_trust_proxy_ssl_header_fals_no_activa_res(value):
    header, _ = _proxy_settings(TRUST_PROXY_SSL_HEADER=value)
    assert header is None


def test_csrf_trusted_origins_separats_per_comes_i_sense_buits():
    _, origins = _proxy_settings(CSRF_TRUSTED_ORIGINS='https://api.example.com, https://admin.example.com,')
    assert origins == ['https://api.example.com', 'https://admin.example.com']
