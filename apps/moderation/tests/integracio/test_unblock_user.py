"""Comanda `unblock_user <uid> [--reset-strikes]`: l'única via per desbloquejar un usuari."""
import time
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.core import rate_limit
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


def test_treu_tambe_el_bloqueig_automatic(blocked):
    with patch.object(rate_limit, '_upstash', return_value=2) as upstash:
        call_command('unblock_user', 'u1', stdout=StringIO())
    assert upstash.call_args.args == ('DEL', rate_limit._key('block', 'uid:u1'), rate_limit._key('blocks', 'uid:u1'))
    assert [row['subject_uid'] for row in audit_rows('security.user_rate_unblocked')] == ['u1']


def test_sense_upstash_avisa(blocked):
    err = StringIO()
    call_command('unblock_user', 'u1', stdout=StringIO(), stderr=err)
    assert "no s'ha tret" in err.getvalue()


def test_llista_els_bloquejats(world):
    rate_limit._block_user('u1', '203.0.113.7', 'photos')
    rate_limit._block_user('sense-perfil', '203.0.113.7', 'read')
    [row] = audit_rows('security.user_rate_blocked')
    assert (row['subject_uid'], row['metadata']) == ('u1', {'hours': 1, 'count': 1, 'bucket': 'photos'})
    out = StringIO()
    with patch.object(rate_limit, '_upstash', return_value=[str(int(time.time() * 1000) + 3_600_000)]):
        call_command('unblock_user', '--list', stdout=out)
    assert 'u1  fins a ' in out.getvalue() and '1 usuaris bloquejats' in out.getvalue()


def test_sense_uid_o_sense_upstash_la_llista_es_command_error(world):
    with pytest.raises(CommandError):
        call_command('unblock_user')
    rate_limit._block_user('u1', '203.0.113.7', 'read')
    with pytest.raises(CommandError):
        call_command('unblock_user', '--list')


def test_diu_si_no_n_hi_havia_cap_d_automatic(blocked):
    out = StringIO()
    with patch.object(rate_limit, '_upstash', return_value=0):
        call_command('unblock_user', 'u1', stdout=out)
    assert 'No tenia cap bloqueig automàtic' in out.getvalue()
