"""
Tests e2e amb un servidor real: `python manage.py e2e visits` (docs/guides/e2e.md).

Carrega les seeds, engega els serveis (`apps.core.e2e.services`), executa els `tests/e2e/` de les apps, ho esborra tot
i comprova que la base de dades ha quedat com estava. Amb `--serve` no executa cap test: deixa l'API engegada amb les
dades de prova fins que es prem Ctrl+C. Mentrestant, amb les variables que escriu, `pytest apps/visits/tests/e2e`
executa els e2e sense tornar-ho a engegar tot.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from apps.core import seeding
from apps.core.e2e.services import ServiceError, Stack
from apps.core.seeding.base import DB

# `user.deleted` no desa cap identificador (RGPD): l'únic que la relaciona amb els tests és quan s'ha escrit.
_DELETE_ANONYMOUS_AUDIT = """DELETE FROM audit.audit_logs WHERE action = 'user.deleted' AND created_at >= %s
AND actor_uid IS NULL AND subject_uid IS NULL AND target_id IS NULL"""


def with_e2e():
    return sorted(path.parent.parent.name for path in Path(settings.BASE_DIR, 'apps').glob('*/tests/e2e'))


class Command(BaseCommand):
    help = "Executa els tests e2e de les apps indicades (sense cap, totes) contra Postgres local o Neon dev."

    def add_arguments(self, parser):
        parser.add_argument('apps', nargs='*', help='Apps a provar (sense cap, totes les que tenen tests/e2e)')
        parser.add_argument('-k', dest='expression', help='Filtre de pytest per nom de test')
        parser.add_argument('--serve', action='store_true', help="Només engega l'API amb les dades de prova")

    def handle(self, *args, expression=None, serve=False, **options):
        labels = options['apps'] or (seeding.available() if serve else with_e2e())
        unknown = set(labels) - set(with_e2e()) - set(seeding.available())
        if unknown:
            raise CommandError(f"Apps sense e2e ni seeds: {', '.join(sorted(unknown))}")
        try:
            target = seeding.check_target()
            seeding.cleanup()
            before, started_at = seeding.fingerprint(), self._now()
            log_dir = tempfile.mkdtemp(prefix='refugis-e2e-logs-')
            self.stdout.write(f'BD: {target} · logs: {log_dir}')
            try:
                seeding.load([label for label in labels if label in seeding.available()] or ['core'])
                with Stack(log_dir) as stack:
                    code = self._serve(stack, target) if serve else self._pytest(stack, target, labels, expression)
            finally:
                seeding.cleanup()
                with connections[DB].cursor() as cur:
                    cur.execute(_DELETE_ANONYMOUS_AUDIT, [started_at])
        except (seeding.SeedError, ServiceError) as exc:
            raise CommandError(str(exc))
        after = seeding.fingerprint()
        changed = [table for table in before if before[table] != after[table]]
        if changed:
            raise CommandError(f"La BD no ha quedat com estava: {', '.join(changed)}")
        self.stdout.write(self.style.SUCCESS('La BD ha quedat exactament com estava'))
        if code:
            raise CommandError('Hi ha e2e que fallen')

    def _now(self):
        with connections[DB].cursor() as cur:
            cur.execute('SELECT now()')
            return cur.fetchone()[0]

    def _pytest(self, stack, target, labels, expression):
        folders = [f'apps/{label}/tests/e2e' for label in labels if label in with_e2e()]
        if not folders:
            raise CommandError('Cap de les apps indicades té tests/e2e')
        env = {**os.environ, **self._variables(stack, target)}
        args = [sys.executable, '-m', 'pytest', *folders, *(['-k', expression] if expression else [])]
        return subprocess.run(args, cwd=settings.BASE_DIR, env=env, check=False).returncode

    @staticmethod
    def _variables(stack, target):
        return {'E2E_BASE_URL': stack.base_url, 'E2E_AUTH_HOST': stack.auth_host, 'E2E_TARGET': target}

    def _serve(self, stack, target):
        self.stdout.write(f'API a {stack.base_url}/api/ · Swagger a {stack.base_url}/swagger/\n'
                          'Token: `python manage.py dev_token anna` (o admin, biel...) · Ctrl+C per acabar i netejar\n'
                          + '\n'.join(f'{name}={value}' for name, value in self._variables(stack, target).items()))
        self.stdout.flush()
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0
