"""
Conftest arrel del projecte per configurar l'entorn de tests.
Les variables d'entorn s'han de configurar AQUÍ perquè
pytest carrega aquest fitxer ABANS que qualsevol altre conftest
i abans que els fitxers de test s'importin.
"""
import os

os.environ['TESTING'] = 'true'
os.environ['R2_ACCESS_KEY_ID'] = 'test_access_key'
os.environ['R2_SECRET_ACCESS_KEY'] = 'test_secret_key'
os.environ['R2_ENDPOINT'] = 'https://test.r2.cloudflarestorage.com'
os.environ['R2_BUCKET_NAME'] = 'test-bucket'
os.environ['UPSTASH_REDIS_REST_URL'] = ''
os.environ['UPSTASH_REDIS_REST_TOKEN'] = ''


import pytest  # noqa: E402
from unittest.mock import patch  # noqa: E402

pytest_plugins = ['apps.core.e2e.plugin']


@pytest.fixture(autouse=True)
def _block_real_firebase():
    with patch('firebase_admin.get_app', side_effect=ValueError('no app')):
        yield


@pytest.fixture(autouse=True)
def push_queue():
    """Cap test envia notificacions en segon pla: les que es demanen queden a `push_queue.call_args_list`."""
    with patch('apps.notifications.services._executor.submit') as submit:
        yield submit


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    from apps.core import rate_limit
    rate_limit.reset()


@pytest.fixture(autouse=True)
def _restore_view_policies():
    from rest_framework.views import APIView

    def subclasses(cls):
        for sub in cls.__subclasses__():
            yield sub
            yield from subclasses(sub)

    attrs = ('permission_classes', 'authentication_classes')
    views = set(subclasses(APIView))
    snapshot = {(cls, a): cls.__dict__.get(a, None) for cls in views for a in attrs}
    yield
    for (cls, attr), value in snapshot.items():
        if value is None:
            if attr in cls.__dict__:
                delattr(cls, attr)
        elif cls.__dict__.get(attr) is not value:
            setattr(cls, attr, value)


@pytest.fixture(autouse=True)
def firebase_accounts():
    with patch('apps.accounts.services.firebase_auth.get_user') as get_user, \
            patch('apps.accounts.services.firebase_auth.delete_user') as delete_user:
        yield type('FirebaseAccounts', (), {'get_user': get_user, 'delete_user': delete_user})


@pytest.fixture(autouse=True)
def _mock_audit_log(request):
    if request.node.get_closest_marker('real_audit_log'):
        yield None
        return
    with patch('apps.audit.services.AuditLogService.log', return_value=True) as mock_log:
        yield mock_log


@pytest.fixture(autouse=True)
def _mock_permission_user_lookup(request):
    if request.node.get_closest_marker('real_permissions'):
        yield None
        return
    from datetime import datetime, timezone
    from apps.accounts.models import UserAccount
    user = UserAccount(uid='perm_user', age_confirmed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                       age_threshold=16, is_blocked=False)
    with patch('apps.auth.permissions.get_user_for_permissions', return_value=user) as mock_lookup:
        yield mock_lookup


_PG_ENV_VARS = ('TEST_DATABASE_URL_APP', 'TEST_DATABASE_URL_MIGRATOR')


def pytest_collection_modifyitems(config, items):
    missing = [v for v in _PG_ENV_VARS if not os.environ.get(v)]
    if not missing:
        return
    skip = pytest.mark.skip(
        reason=f"Postgres local no configurat: falta {', '.join(missing)} "
               f"(executa scripts/dev/setup_local_postgres.sh i exporta les URLs)")
    for item in items:
        if item.get_closest_marker('db_infra'):
            item.add_marker(skip)


@pytest.fixture
def app_db(django_db_setup, django_db_blocker):
    from django.db import connections
    with django_db_blocker.unblock():
        conn = connections['default']
        assert conn.vendor == 'postgresql', f"`default` ha de ser Postgres, és {conn.vendor}"
        assert not conn.in_atomic_block
        yield conn


@pytest.fixture
def migrator_db(django_db_setup, django_db_blocker):
    from django.db import connections
    with django_db_blocker.unblock():
        if 'migrator' not in connections.databases:
            pytest.fail("L'alias de BD `migrator` no està definit a settings.DATABASES")
        yield connections['migrator']


@pytest.fixture(scope='session')
def django_db_setup(django_test_environment, django_db_blocker):
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections

    if 'migrator' in settings.DATABASES:
        from refugis_lliures.settings import _LOCAL_DB_HOSTS
        host = settings.DATABASES['migrator'].get('HOST') or ''
        if host not in _LOCAL_DB_HOSTS and not host.endswith('.localhost'):
            pytest.exit(f'Els tests només poden córrer contra un Postgres local (HOST={host!r}).', returncode=2)
        with django_db_blocker.unblock():
            call_command('migrate', database='migrator', interactive=False, verbosity=0)
        yield
        with django_db_blocker.unblock():
            connections.close_all()
    else:
        from django.test.utils import setup_databases, teardown_databases
        with django_db_blocker.unblock():
            db_cfg = setup_databases(verbosity=0, interactive=False)
        yield
        with django_db_blocker.unblock():
            teardown_databases(db_cfg, verbosity=0)


@pytest.fixture(autouse=True)
def _rls_hook_sense_bd(request):
    if any(request.node.get_closest_marker(m) for m in ('rls', 'django_db', 'db_infra')):
        yield
        return
    with patch('apps.core.rls_hook.apply_context'):
        yield
