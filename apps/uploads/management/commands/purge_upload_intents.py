import logging

from django.core.management.base import BaseCommand, CommandError

from apps.uploads import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Esborra els intents de pujada caducats i els seus fitxers de quarantine/'

    def handle(self, *args, **options):
        try:
            purged = services.purge_expired_intents()
        except Exception as exc:
            logger.exception("Error en purgar els intents de pujada")
            raise CommandError('Error en purgar els intents de pujada') from exc
        self.stdout.write(f'Intents de pujada purgats: {purged}')
