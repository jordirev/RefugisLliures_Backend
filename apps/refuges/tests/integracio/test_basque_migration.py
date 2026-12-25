"""Migració de dades `0005_basque_descriptions`: afegeix el basc als refugis que ja són a la BD (rol `migrator`)."""
import importlib
import json
from types import SimpleNamespace

import pytest

from apps.core.testing import fetch_all
from apps.refuges.tests.integracio.test_load_refuges import record, run

pytestmark = [pytest.mark.db_infra, pytest.mark.integration]

migration = importlib.import_module('apps.refuges.migrations.0005_basque_descriptions')
OLD = {'ca': 'Cabana', 'es': 'Cabaña', 'en': 'Hut'}


@pytest.fixture
def migrate(wipe_catalog, tmp_path, monkeypatch):
    """Carrega els refugis A i B sense basc; `migrate()` aplica la migració amb el catàleg que ja en porta."""
    records = [record(name, lat=lat, description=f'Cabane {name}', description_translations=OLD)
               for name, lat in (('A', 42.5), ('B', 43))]
    path = tmp_path / 'old.json'
    path.write_text(json.dumps(records), encoding='utf-8')
    run(json_path=path)
    catalog = [{**r, 'description_translations': {**OLD, 'eu': f"Etxola {r['name']}"}} for r in records]
    monkeypatch.setattr(migration, 'read', lambda: catalog)
    return lambda: migration.forwards(None, SimpleNamespace(connection=wipe_catalog))


def translations(db):
    return {name: json.loads(texts) for name, texts in fetch_all(
        db, 'SELECT name, description_translations::text FROM refuges.refuges')}


def test_afegeix_el_basc_i_conserva_la_resta(migrate, wipe_catalog):
    migrate()
    migrate()                                                       # repetir-la dona el mateix
    assert translations(wipe_catalog) == {'A': {**OLD, 'eu': 'Etxola A'}, 'B': {**OLD, 'eu': 'Etxola B'}}


def test_una_descripcio_editada_no_rep_la_traduccio_del_text_antic(migrate, wipe_catalog):
    with wipe_catalog.cursor() as cur:
        cur.execute("UPDATE refuges.refuges SET description = 'Text nou', description_translations = '{}' "
                    "WHERE name = 'A'")
    migrate()
    assert translations(wipe_catalog) == {'A': {}, 'B': {**OLD, 'eu': 'Etxola B'}}
