"""`visits.0003`: les files passen de les dues taules a la nova i tornen, sense perdre res, amb la migració de debò."""
from datetime import date, datetime, timezone

import pytest
from django.db import connections, transaction
from django.db.migrations.executor import MigrationExecutor

from apps.core.testing import fetch_all

pytestmark = [pytest.mark.db_infra, pytest.mark.integration, pytest.mark.real_permissions]

BEFORE, AFTER = [('visits', '0002_drop_empty_visits_trigger')], [('visits', '0003_single_participants_table')]
D1, D2 = date(2030, 1, 1), date(2030, 1, 2)
T1, T2 = datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 2, 1, tzinfo=timezone.utc)


def migrate(targets):
    MigrationExecutor(connections['migrator']).migrate(targets)


def new_rows(conn):
    return fetch_all(conn, 'SELECT refuge_id, visit_date, user_uid, num_visitors, created_at '
                           'FROM activity.visit_participants ORDER BY visit_date, user_uid')


def catalog(conn):
    """Restriccions, índexs, polítiques, grants, triggers i vista de les taules de visites."""
    return [fetch_all(conn, query) for query in (
        "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE connamespace = 'activity'::regnamespace AND conrelid::regclass::text LIKE '%visit%' ORDER BY 1, 2",
        "SELECT indexdef FROM pg_indexes WHERE schemaname = 'activity' AND tablename LIKE '%visit%' ORDER BY 1",
        "SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies "
        "WHERE schemaname = 'activity' AND tablename LIKE '%visit%' ORDER BY 1, 2",
        "SELECT oid::regclass::text, relrowsecurity, relacl::text FROM pg_class "
        "WHERE relnamespace = 'activity'::regnamespace AND relkind IN ('r', 'v') AND relname LIKE '%visit%' ORDER BY 1",
        "SELECT tgname FROM pg_trigger WHERE tgrelid::regclass::text LIKE 'activity.%visit%' AND NOT tgisinternal",
        "SELECT definition FROM pg_views WHERE schemaname = 'activity'")]


def test_enrere_i_endavant_amb_files_de_debo(migrator_db):
    with transaction.atomic(using='migrator'), migrator_db.cursor() as cur:
        cur.execute('DELETE FROM activity.visit_participants')
        cur.execute("INSERT INTO users.users (uid) VALUES ('m1'), ('m2')")
        cur.execute("INSERT INTO refuges.refuges (name, coord, description) VALUES "
                    "('M', ST_GeogFromText('SRID=4326;POINT(1 42)'), 'd') RETURNING id")
        refuge = cur.fetchone()[0]
        rows = [(refuge, D1, 'm1', 3, T1), (refuge, D1, 'm2', 2, T2), (refuge, D2, 'm1', 1, T2)]
        cur.executemany('INSERT INTO activity.visit_participants (refuge_id, visit_date, user_uid, num_visitors, '
                        'created_at) VALUES (%s, %s, %s, %s, %s)', rows)
        cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
        schema = catalog(migrator_db)

        migrate(BEFORE)
        assert fetch_all(migrator_db, """
            SELECT v.refuge_id, v.visit_date, p.user_uid, p.num_visitors, p.created_at FROM activity.refuge_visits v
              JOIN activity.refuge_visit_participants p ON p.visit_id = v.id ORDER BY 2, 3""") == rows
        assert fetch_all(migrator_db, 'SELECT visit_date, created_at, total_visitors FROM activity.refuge_visits v '
                                      'JOIN activity.refuge_visit_totals t ON t.visit_id = v.id ORDER BY 1'
                         ) == [(D1, T1, 5), (D2, T2, 1)]
        # L'esquema d'abans funciona sencer: el trigger esborra la visita que es queda sense ningú.
        cur.execute('DELETE FROM activity.refuge_visit_participants p USING activity.refuge_visits v '
                    'WHERE v.id = p.visit_id AND v.visit_date = %s', [D2])
        assert fetch_all(migrator_db, 'SELECT visit_date FROM activity.refuge_visits') == [(D1,)]

        migrate(AFTER)
        assert new_rows(migrator_db) == rows[:2]
        assert catalog(migrator_db) == schema
        transaction.set_rollback(True, using='migrator')
