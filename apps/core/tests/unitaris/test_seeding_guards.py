"""Les seeds es neguen a funcionar fora d'un Postgres local o de la branca `dev` de Neon (sense tocar cap BD)."""
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command

from apps.core import seeding
from refugis_lliures import settings as project

NEON = {'migrator': {'HOST': 'ep-exemple.eu-central-1.aws.neon.tech'}}


@pytest.fixture(autouse=True)
def _entorn(monkeypatch):
    for name in ('PRODUCTION', 'RENDER'):
        monkeypatch.delenv(name, raising=False)


def _branch(value):
    return patch.object(project, 'config', lambda name, default='': value if name == 'NEON_BRANCH' else default)


def test_local_i_neon_dev_s_accepten(settings):
    settings.DATABASES = {'migrator': {'HOST': '127.0.0.1'}}
    assert seeding.check_target() == 'local'
    settings.DATABASES = NEON
    with _branch('dev'):
        assert seeding.check_target() == 'dev'


@pytest.mark.parametrize('branch', ['', 'production', 'DEV ', 'development'])
def test_qualsevol_altra_branca_de_neon_es_rebutja(settings, branch):
    settings.DATABASES = NEON
    with _branch(branch), pytest.raises(seeding.SeedError):
        seeding.check_target()


@pytest.mark.parametrize('flag', ['PRODUCTION', 'RENDER'])
def test_produccio_es_rebutja_encara_que_la_branca_digui_dev(settings, monkeypatch, flag):
    settings.DATABASES = NEON
    monkeypatch.setenv(flag, 'true')
    with _branch('dev'), pytest.raises(seeding.SeedError):
        seeding.load(['core'])
    with _branch('dev'), pytest.raises(CommandError):
        call_command('seed_cleanup')


def test_sense_connexio_de_migrator_es_rebutja(settings):
    settings.DATABASES = {'default': {'HOST': '127.0.0.1'}}
    with pytest.raises(seeding.SeedError, match='DATABASE_URL_MIGRATOR'):
        seeding.check_target()


def test_les_dependencies_van_primer_i_una_app_desconeguda_falla():
    assert seeding.closure(['moderation']) == ['core', 'refuges', 'experiences', 'moderation']
    with pytest.raises(seeding.SeedError, match='no té seeds'):
        seeding.closure(['inexistent'])


def test_els_ids_son_deterministes_i_portan_la_marca():
    assert seeding.seed_id('llac') == seeding.seed_id('llac') != seeding.seed_id('cim')
    assert str(seeding.seed_id('llac')).startswith(seeding.ID_PREFIX)
