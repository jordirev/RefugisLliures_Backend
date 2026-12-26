from importlib import import_module
from importlib.util import find_spec

from django.apps import apps
from django.conf import settings
from django.db import connections, transaction
from psycopg import sql

from .base import DB, ID_PREFIX, NAME_PREFIX, UID_PREFIX, Seed, SeedError

PARAMS = {'uid': UID_PREFIX, 'id': ID_PREFIX, 'name': NAME_PREFIX}
_SCHEMAS = ('users', 'refuges', 'activity', 'proposals', 'moderation', 'audit')


def _identifier(table):
    return sql.Identifier(*table.split('.'))


def _module(label):
    return import_module(f'apps.{label}.seeds')


def available():
    names = (config.name for config in apps.get_app_configs() if config.name.startswith('apps.'))
    return sorted(name.split('.', 1)[1] for name in names if find_spec(f'{name}.seeds'))


def closure(labels):
    ordered = []

    def visit(label, path):
        if label in path:
            raise SeedError(f"Dependència circular entre seeds: {' -> '.join([*path, label])}")
        if label not in available():
            raise SeedError(f"L'app «{label}» no té seeds. Disponibles: {', '.join(available())}")
        for required in _module(label).REQUIRES:
            visit(required, [*path, label])
        if label not in ordered:
            ordered.append(label)

    for label in labels:
        visit(label, [])
    return ordered


def _dependents(labels):
    return [label for label in closure(available()) if set(closure([label])) & set(labels)]


def check_target():
    from refugis_lliures import settings as project
    if DB not in settings.DATABASES:
        raise SeedError('Falta DATABASE_URL_MIGRATOR (o TEST_DATABASE_URL_MIGRATOR amb USE_TEST_DATABASE=1)')
    if project._env_flag('PRODUCTION') or project._env_flag('RENDER'):
        raise SeedError('Les seeds no s\'executen mai contra producció')
    host = settings.DATABASES[DB]['HOST']
    if host in project._LOCAL_DB_HOSTS or host.endswith('.localhost'):
        return 'local'
    if project.config('NEON_BRANCH', default='') == 'dev':
        return 'dev'
    raise SeedError('Les seeds només s\'executen contra un Postgres local o la branca `dev` de Neon (NEON_BRANCH=dev)')


def _delete(cur, labels):
    deleted = {}
    for label in reversed(closure(labels)):
        if label not in labels:
            continue
        for table, where in _module(label).CLEANUP:
            cur.execute(sql.SQL('DELETE FROM {} WHERE {}').format(_identifier(table), sql.SQL(where)), PARAMS)
            if cur.rowcount:
                deleted[table] = deleted.get(table, 0) + cur.rowcount
    return deleted


def cleanup(labels=None):
    check_target()
    with transaction.atomic(using=DB), connections[DB].cursor() as cur:
        return _delete(cur, _dependents(labels) if labels else available())


def load(labels):
    check_target()
    ordered = closure(labels)
    seed = Seed()
    with transaction.atomic(using=DB):
        with connections[DB].cursor() as cur:
            _delete(cur, available())
        for label in ordered:
            _module(label).load(seed)
    return ordered, dict(seed.created)


def fingerprint():
    with connections[DB].cursor() as cur:
        cur.execute(
            "SELECT schemaname || '.' || tablename FROM pg_tables WHERE schemaname = ANY(%s) ORDER BY 1",
            [list(_SCHEMAS)])
        tables = [row[0] for row in cur.fetchall()]
        result = {}
        for table in tables:
            cur.execute(sql.SQL('SELECT count(*), coalesce(sum(hashtextextended(t::text, 0)), 0)::text FROM {} t')
                        .format(_identifier(table)))
            result[table] = cur.fetchone()
    return result
