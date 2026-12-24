"""`audit.0002`: FK `INITIALLY IMMEDIATE` (encara `DEFERRABLE`) i índex de caducitat sencer; la reversa ho desfà."""
from importlib import import_module

import pytest
from django.db import transaction

from apps.core.testing import fetch_all, fetch_one

pytestmark = [pytest.mark.db_infra, pytest.mark.integration, pytest.mark.real_permissions]


def state(conn):
    fks = fetch_all(conn, "SELECT condeferrable, condeferred FROM pg_constraint "
                          "WHERE contype = 'f' AND conrelid = 'audit.audit_logs'::regclass")
    index = fetch_one(conn, "SELECT indexdef FROM pg_indexes WHERE schemaname = 'audit' "
                            "AND indexname = 'audit_logs_expire_idx'")[0]
    return fks, 'WHERE' in index


def test_forward_i_reversa(migrator_db):
    migration = import_module('apps.audit.migrations.0002_immediate_fks_full_expire_index')
    assert state(migrator_db) == ([(True, False)] * 2, False)
    with transaction.atomic(using='migrator'), migrator_db.cursor() as cur:
        for statement in migration.INDEX_REVERSE_SQL + migration.FK_REVERSE_SQL:
            cur.execute(statement)
        assert state(migrator_db) == ([(True, True)] * 2, True)
        for statement in migration.FK_FORWARD_SQL + migration.INDEX_FORWARD_SQL:
            cur.execute(statement)
        assert state(migrator_db) == ([(True, False)] * 2, False)
        transaction.set_rollback(True, using='migrator')


@pytest.mark.django_db
def test_el_codi_anterior_continua_funcionant_amb_la_migracio_aplicada(world):
    """El `log` antic alternava les FK amb `SET CONSTRAINTS`: amb `NOT DEFERRABLE` fallaria i perdria les entrades."""
    from django.db import connection
    names = 'audit.audit_logs_actor_uid_fk, audit.audit_logs_subject_uid_fk'
    with connection.cursor() as cur:
        cur.execute(f'SET CONSTRAINTS {names} IMMEDIATE')
        cur.execute(f'SET CONSTRAINTS {names} DEFERRED')
