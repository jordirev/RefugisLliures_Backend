import logging

from django.core.management.base import BaseCommand, CommandError

from apps.proposals import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Passa a moderació les propostes que l'autor no ha revisat a temps"

    def handle(self, *args, **options):
        try:
            released = services.release_unchecked()
        except Exception as exc:
            logger.exception('Error en passar a moderació les propostes no revisades')
            raise CommandError('Error en passar a moderació les propostes no revisades') from exc
        self.stdout.write(f'Propostes passades a moderació: {released}')
