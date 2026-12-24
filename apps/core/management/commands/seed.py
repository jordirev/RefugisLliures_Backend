"""Carrega dades de prova per app: `python manage.py seed visits doubts` (docs/guides/seeds.md)."""
from django.core.management.base import BaseCommand, CommandError

from apps.core import seeding


class Command(BaseCommand):
    help = "Carrega les dades de prova de les apps indicades i de les que necessiten (només BD local o Neon dev)."

    def add_arguments(self, parser):
        parser.add_argument('apps', nargs='*', help='Apps a carregar (sense cap, totes)')
        parser.add_argument('--list', action='store_true', dest='show', help='Mostra les apps i què necessiten')

    def handle(self, *args, show=False, **options):
        try:
            if show:
                for label in seeding.available():
                    requires = seeding.closure([label])[:-1]
                    self.stdout.write(f"{label}: {', '.join(requires) or 'no necessita res'}")
                return
            target = seeding.check_target()
            ordered, created = seeding.load(options['apps'] or seeding.available())
        except seeding.SeedError as exc:
            raise CommandError(str(exc))
        self.stdout.write(f"BD: {target} · apps: {', '.join(ordered)}")
        for table, rows in sorted(created.items()):
            self.stdout.write(f'  {table}: {rows}')
        self.stdout.write(self.style.SUCCESS(f'{sum(created.values())} files creades'))
