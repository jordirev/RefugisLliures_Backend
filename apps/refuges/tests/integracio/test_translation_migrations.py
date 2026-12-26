"""Migracions que afegeixen traduccions, i els seus hashes, als refugis que ja són a la BD (rol `migrator`)."""
import importlib
import json
from types import SimpleNamespace

import pytest

from apps.core.testing import fetch_all
from apps.refuges.tests.integracio.test_load_refuges import record, run
from apps.refuges.translations import translation_hashes

pytestmark = [pytest.mark.db_infra, pytest.mark.integration]

OLD = {'ca': 'Cabana', 'es': 'Cabaña', 'en': 'Hut'}


@pytest.fixture(params=[('0005_basque_descriptions', ['eu']), ('0010_galician_aranese_portuguese', ['gl', 'oc', 'pt'])],
                ids=['0005', '0010'])
def step(request, wipe_catalog, tmp_path, monkeypatch):
    """Carrega els refugis A i B sense les traduccions; `step.migrate()` aplica la migració amb el catàleg que les porta."""
    name, codes = request.param
    migration = importlib.import_module(f'apps.refuges.migrations.{name}')
    records = [record(name, lat=lat, description=f'Cabane {name}', description_translations=OLD)
               for name, lat in (('A', 42.5), ('B', 43))]
    path = tmp_path / 'old.json'
    path.write_text(json.dumps(records), encoding='utf-8')
    run(json_path=path)
    catalog = [{**r, 'description_translations': {**OLD, **{c: f"Text {c} {r['name']}" for c in codes}}} for r in records]
    monkeypatch.setattr(migration, 'read', lambda: catalog)
    return SimpleNamespace(
        texts=lambda name: {**OLD, **{c: f'Text {c} {name}' for c in codes}}, codes=codes,
        migrate=lambda: migration.forwards(None, SimpleNamespace(connection=wipe_catalog)))


def column(db, name):
    return {refuge: json.loads(value) for refuge, value in fetch_all(db, f'SELECT name, {name}::text FROM refuges.refuges')}


def test_afegeix_les_traduccions_i_conserva_la_resta(step, wipe_catalog):
    step.migrate()
    step.migrate()                                                  # repetir-la dona el mateix
    assert column(wipe_catalog, 'description_translations') == {'A': step.texts('A'), 'B': step.texts('B')}


def test_una_descripcio_editada_no_rep_les_traduccions_del_text_antic(step, wipe_catalog):
    with wipe_catalog.cursor() as cur:
        cur.execute("UPDATE refuges.refuges SET description = 'Text nou' WHERE name = 'A'")
    step.migrate()
    assert column(wipe_catalog, 'description_translations') == {'A': OLD, 'B': step.texts('B')}


@pytest.mark.parametrize('step', [('0010_galician_aranese_portuguese', ['gl', 'oc', 'pt'])], indirect=True, ids=['0010'])
def test_els_hashes_de_les_migracions_son_els_del_codi(step, wipe_catalog):
    """`md5` de PostgreSQL i `text_hash` han de coincidir: si no, cap traducció no es serviria."""
    with wipe_catalog.cursor() as cur:
        cur.execute("UPDATE refuges.refuges SET description_translation_hashes = '{}'")
        cur.execute("UPDATE refuges.refuges SET description = 'Editat', description_translations = '{}' WHERE name = 'A'")
        cur.execute(importlib.import_module('apps.refuges.migrations.0009_description_translation_hashes').FILL)
    step.migrate()
    assert column(wipe_catalog, 'description_translation_hashes') == {
        'A': {}, 'B': translation_hashes('Cabane B', ('fr', *OLD, *step.codes))}
