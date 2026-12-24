"""`moderation.0002`: la unicitat de les automàtiques només compta les pendents; la reversa ho desfà."""
from importlib import import_module

import pytest
from django.db import transaction

from apps.core.testing import fetch_one

pytestmark = [pytest.mark.db_infra, pytest.mark.integration, pytest.mark.real_permissions]


def index(conn):
    return fetch_one(conn, "SELECT indexdef FROM pg_indexes WHERE schemaname = 'moderation' "
                           "AND indexname = 'media_reports_unique_auto_uq'")[0]


def test_forward_i_reversa(migrator_db):
    migration = import_module('apps.moderation.migrations.0002_unique_pending_auto_report')
    assert 'pending' in index(migrator_db)
    with transaction.atomic(using='migrator'), migrator_db.cursor() as cur:
        for statement in migration.REVERSE_SQL:
            cur.execute(statement)
        old = index(migrator_db)
        assert 'automatic' in old and 'pending' not in old and 'NULLS NOT DISTINCT' in old
        for statement in migration.FORWARD_SQL:
            cur.execute(statement)
        assert 'pending' in index(migrator_db) and 'NULLS NOT DISTINCT' in index(migrator_db)
        transaction.set_rollback(True, using='migrator')
