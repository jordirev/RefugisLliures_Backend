"""Migració de dades `0004_catalog_2026_12`: porta el catàleg nou a una BD que ja té refugis (rol `migrator`)."""
import importlib
import json
from types import SimpleNamespace

import pytest

from apps.core.testing import fetch_all, fetch_one
from apps.refuges.tests.integracio.test_load_refuges import record, run

pytestmark = [pytest.mark.db_infra, pytest.mark.integration]

migration = importlib.import_module('apps.refuges.migrations.0004_catalog_2026_12')
FR = {'ca': 'Text nou', 'es': 'Texto nuevo', 'en': 'New text'}


def new(name, **fields):
    return record(name, **{'description': f'{name} (nou)', 'description_translations': FR, 'surname': None, **fields})


@pytest.fixture
def migrate(wipe_catalog, tmp_path, monkeypatch):
    """`migrate(abans, després, surten, moguts)`: carrega el catàleg antic, prepara la BD i aplica la migració."""
    def load(old):
        path = tmp_path / 'old.json'
        path.write_text(json.dumps(old), encoding='utf-8')
        run(json_path=path)

    def apply(records, surten=(), moguts=()):
        files = {'final_data_refuges.json': records,
                 'canvis_2026_12.json': {'surten': list(surten), 'enllacos_moguts': list(moguts)}}
        monkeypatch.setattr(migration, 'read', files.__getitem__)
        migration.forwards(None, SimpleNamespace(connection=wipe_catalog))

    yield SimpleNamespace(load=load, apply=apply, db=wipe_catalog)
    execute(wipe_catalog, 'DELETE FROM proposals.refuge_proposals')         # no s'esborren amb el refugi


def ids(db):
    return dict(fetch_all(db, 'SELECT name, id FROM refuges.refuges'))


def execute(db, sql, params=None):
    with db.cursor() as cur:
        cur.execute(sql, params)


def test_actualitza_el_refugi_sense_canviar_li_l_id(migrate):
    migrate.load([record('A')])
    before = ids(migrate.db)['A']
    migrate.apply([new('A', altitude=1600, info_comp={'poele': 1}, links=record('A')['links'][:1])])
    row = fetch_one(migrate.db, 'SELECT r.id, altitude, description, condition, poele, cheminee, '
                                'description_translations::text, '
                                'ARRAY(SELECT url FROM refuges.refuge_links l WHERE l.refuge_id = r.id) '
                                'FROM refuges.refuges r JOIN refuges.refuge_amenities a ON a.refuge_id = r.id')
    assert row[:6] == (before, 1600, 'A (nou)', 0.0, True, False)
    assert json.loads(row[6]) == FR
    assert row[7] == ['https://a.org/A/42.5/1']


def test_aplicar_la_dues_vegades_dona_el_mateix(migrate):
    migrate.load([record('A'), record('B', lat=43)])
    records = [new('A'), new('B', lat=43)]
    migrate.apply(records)
    first = fetch_all(migrate.db, 'SELECT * FROM refuges.refuges ORDER BY id')
    migrate.apply(records)
    assert fetch_all(migrate.db, 'SELECT * FROM refuges.refuges ORDER BY id') == first


def test_separa_un_refugi_mal_fusionat(migrate):
    old = record('A')
    keep, other = old['links']
    migrate.load([old])
    migrate.apply([new('A', links=[keep]), new('A2', lat=43, links=[other])], moguts=[other])
    assert len(ids(migrate.db)) == 2
    assert fetch_all(migrate.db, 'SELECT r.name, l.url FROM refuges.refuge_links l JOIN refuges.refuges r '
                                 'ON r.id = l.refuge_id ORDER BY 1') == [('A', keep), ('A2', other)]


def test_un_duplicat_desapareix_i_passa_els_enllacos(migrate):
    a, b = record('A'), record('B')
    migrate.load([a, b])
    kept = ids(migrate.db)['A']
    migrate.apply([new('A', links=a['links'] + b['links'])], moguts=b['links'],
                  surten=[{'nom': 'B', 'motiu': 'duplicat', 'links': b['links']}])
    assert ids(migrate.db) == {'A': kept}
    assert fetch_one(migrate.db, 'SELECT count(*) FROM refuges.refuge_links')[0] == 4


@pytest.mark.parametrize('motiu, tipus', [('duplicat', 'non gardé'), ('desaparegut', 'fermée')])
def test_un_refugi_amb_contingut_d_usuaris_no_s_esborra(migrate, motiu, tipus):
    a, b = record('A'), record('B')
    migrate.load([a, b])
    old = ids(migrate.db)
    execute(migrate.db, "INSERT INTO users.users (uid) VALUES ('u1')")
    execute(migrate.db, "INSERT INTO users.user_visited_refuges (user_uid, refuge_id) VALUES ('u1', %s)", [old['B']])
    migrate.apply([new('A')], surten=[{'nom': 'B', 'motiu': motiu, 'links': b['links']}])
    assert ids(migrate.db) == old
    assert fetch_one(migrate.db, "SELECT type FROM refuges.refuges WHERE name = 'B'")[0] == tipus
    assert fetch_one(migrate.db, 'SELECT count(*) FROM refuges.refuge_links')[0] == 4


def test_no_trepitja_el_que_ha_canviat_una_proposta_aprovada(migrate):
    migrate.load([record('A')])
    pk = ids(migrate.db)['A']
    execute(migrate.db, "INSERT INTO proposals.refuge_proposals (refuge_id, action, status, payload, refuge_snapshot, "
                        "reviewed_at) VALUES (%s, 'update', 'approved', '{\"description\": \"Meva\", \"places\": 9}', "
                        "'{}', now())", [pk])
    execute(migrate.db, "UPDATE refuges.refuges SET description = 'Meva', places = 9")
    migrate.apply([new('A', altitude=1600, places=2)])
    assert fetch_one(migrate.db, 'SELECT description, description_translations::text, places, altitude, '
                                 'modified_at::text FROM refuges.refuges') == ('Meva', '{}', 9, 1600, '2024-05-17')


def test_la_condicio_votada_es_conserva(migrate):
    migrate.load([record('A')])
    execute(migrate.db, 'UPDATE refuges.refuges SET condition = 2.5, num_contributed_conditions = 2')
    migrate.apply([new('A', info_comp={})])
    assert fetch_one(migrate.db, 'SELECT condition, num_contributed_conditions FROM refuges.refuges') == (2.5, 2)


def test_un_refugi_esborrat_des_de_l_app_no_torna(migrate):
    migrate.load([record('A'), record('B', lat=43)])
    execute(migrate.db, "DELETE FROM refuges.refuges WHERE name = 'B'")
    migrate.apply([new('A'), new('B', lat=43)])
    assert set(ids(migrate.db)) == {'A'}


def test_amb_la_bd_buida_no_fa_res(migrate):
    migrate.apply([new('A')])
    assert ids(migrate.db) == {}
