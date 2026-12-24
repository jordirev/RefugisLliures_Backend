"""Comanda `unblock_user <uid> [--reset-strikes]`: l'única via per desbloquejar un usuari."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.moderation.tests.helpers import audit_rows, sql, user_state

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.integration, pytest.mark.real_permissions,
              pytest.mark.real_audit_log]


@pytest.fixture
def blocked(world):
    sql("UPDATE users.users SET is_blocked = true, blocked_reason = 'moderation_hash_match', blocked_at = now(), "
        "moderation_strikes = 2 WHERE uid = 'u1'")


def test_desbloqueja_conserva_els_strikes_i_ho_audita(blocked):
    out = StringIO()
    call_command('unblock_user', 'u1', stdout=out)
    assert 'Usuari desbloquejat' in out.getvalue()
    assert user_state('u1') == {'strikes': 2, 'is_blocked': False, 'blocked_reason': None, 'blocked_at': None}
    [row] = audit_rows('moderation.user_unblocked')
    assert (row['actor_uid'], row['subject_uid'], row['target_id']) == (None, 'u1', None)
    assert row['metadata'] == {'reset_strikes': False}


def test_reset_strikes(blocked):
    call_command('unblock_user', 'u1', '--reset-strikes', stdout=StringIO())
    assert user_state('u1')['strikes'] == 0 and user_state('u1')['is_blocked'] is False


def test_un_uid_desconegut_es_command_error(blocked):
    with pytest.raises(CommandError):
        call_command('unblock_user', 'fantasma', stdout=StringIO())
    assert audit_rows() == [] and user_state('u1')['is_blocked'] is True
