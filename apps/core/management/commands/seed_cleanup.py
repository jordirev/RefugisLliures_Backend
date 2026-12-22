"""Esborra les dades de prova i deixa la resta com estava: `seed_cleanup [apps]` (docs/guides/seeds.md)."""
from django.core.management.base import BaseCommand, CommandError

from apps.core import seeding


class Command(BaseCommand):
    help = "Esborra només el que han creat les seeds (i les peticions fetes amb els seus usuaris i refugis)."

    def add_arguments(self, parser):
        parser.add_argument('apps', nargs='*',
                            help="Apps a netejar, amb les que en depenen (sense cap, totes)")

    def handle(self, *args, **options):
        try:
            seeding.closure(options['apps'])
            target = seeding.check_target()
            deleted = seeding.cleanup(options['apps'])
        except seeding.SeedError as exc:
            raise CommandError(str(exc))
        self.stdout.write(f'BD: {target}')
        for table, rows in sorted(deleted.items()):
            self.stdout.write(f'  {table}: {rows}')
        self.stdout.write(self.style.SUCCESS(f'{sum(deleted.values())} files esborrades'))
