import logging

from django.core.management.base import BaseCommand, CommandError

from apps.moderation import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Esborra les denúncies i els avisos de moderació caducats'

    def handle(self, *args, **options):
        try:
            purged = services.purge_expired()
        except Exception as exc:
            logger.exception('Error en purgar la moderació')
            raise CommandError('Error en purgar la moderació') from exc
        self.stdout.write(f"Denúncies purgades: {purged['reports']}")
        self.stdout.write(f"Avisos purgats: {purged['notices']}")
