"""Migració de dades `0007_emergency_refuges`: els refugis de la FEEC i dos de la UEC són d'emergència (rol `migrator`)."""
import importlib
import json
from pathlib import Path

import pytest

from apps.core.testing import fetch_all
from apps.refuges.tests.integracio.test_load_refuges import run

pytestmark = [pytest.mark.db_infra, pytest.mark.integration]

migration = importlib.import_module('apps.refuges.migrations.0007_emergency_refuges')
CATALOG = Path(migration.__file__).resolve().parents[1] / 'data' / 'final_data_refuges.json'
EMERGENCY = ['Refuge Baiau Josep M. Montfort', 'Refuge Mataro', 'Refuge Mont-Roig "Enric Pujol"', 'Refuge de Baborte',
             'Refuge de Broate', 'Refuge de Mulleres (ou Molieres)', 'Refugi nou de Besiberri']


def test_el_cataleg_i_la_migracio_donen_els_mateixos_refugis_d_emergencia(wipe_catalog, tmp_path):
    catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
    assert sorted(r['name'] for r in catalog if r['type'] == 'emergence') == EMERGENCY

    before = tmp_path / 'abans.json'            # el catàleg d'abans del canvi: cap refugi d'emergència
    before.write_text(json.dumps([{**r, 'type': 'non gardé' if r['type'] == 'emergence' else r['type']}
                                  for r in catalog]), encoding='utf-8')
    run(json_path=before)
    with wipe_catalog.cursor() as cur:
        cur.execute(migration.SQL)
        assert cur.rowcount == 7
    rows = fetch_all(wipe_catalog, "SELECT name FROM refuges.refuges WHERE type = 'emergence'")
    assert sorted(name for name, in rows) == EMERGENCY
