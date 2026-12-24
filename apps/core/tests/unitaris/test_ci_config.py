"""Configuració de CI i tox (chunk 1): postgis, bootstrap, variables TEST_DATABASE_URL_* i branca `migration`."""
import configparser
import os
import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]


def test_tox_passa_les_variables_de_bd_de_test():
    cp = configparser.ConfigParser()
    cp.read(ROOT / 'tox.ini')
    passenv = cp['testenv'].get('passenv', '')
    for v in ('TEST_DATABASE_URL_APP', 'TEST_DATABASE_URL_MIGRATOR'):
        assert v in passenv


@pytest.fixture(scope='module')
def workflow():
    return yaml.safe_load((ROOT / '.github/workflows/django.yml').read_text())


def test_workflow_s_executa_tambe_a_la_branca_migration(workflow):
    on = workflow.get('on', workflow.get(True))
    assert 'migration' in on['push']['branches']
    assert 'pull_request' in on and not (on['pull_request'] or {}).get('branches')      # també PR encadenades
    assert 'develop' in on['push']['branches'] and 'main' in on['push']['branches']


def test_workflow_te_servei_postgis(workflow):
    services = workflow['jobs']['build'].get('services', {})
    assert any('postgis' in s.get('image', '') for s in services.values())


def test_workflow_instal_la_gdal_i_executa_el_bootstrap():
    text = (ROOT / '.github/workflows/django.yml').read_text()
    assert 'gdal' in text.lower()
    assert 'scripts/dev/setup_local_postgres.sh' in text
    assert 'TEST_DATABASE_URL_APP' in text and 'TEST_DATABASE_URL_MIGRATOR' in text


@pytest.mark.parametrize('path', sorted((ROOT / '.github/workflows').glob('*.yml')), ids=lambda path: path.name)
def test_les_accions_van_fixades_a_un_commit_i_el_token_es_de_lectura(path):
    """Una etiqueta (`@v7`) es pot moure a un codi que llegiria els secrets del workflow."""
    text = path.read_text(encoding='utf-8')
    for line in re.findall(r'uses:.*', text):
        assert re.fullmatch(r'uses: [\w./-]+@[0-9a-f]{40}  # v\d+\.\d+\.\d+', line), line
    assert yaml.safe_load(text)['permissions'] in ({'contents': 'read'}, {})


@pytest.mark.skipif(os.name == 'nt', reason="Windows no desa el permís d'execució")
def test_script_de_bootstrap_existeix_i_es_executable():
    p = ROOT / 'scripts/dev/setup_local_postgres.sh'
    assert p.exists() and p.stat().st_mode & 0o111
