import logging

from django.core.management.base import BaseCommand, CommandError

from apps.moderation import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Esborra les denúncies (amb les proves), els avisos caducats i els mitjans retirats quan ja no es pot reclamar'

    def handle(self, *args, **options):
        try:
            evidence = services.purge_expired_evidence()
            purged = services.purge_expired()
            media = services.purge_removed_media()
        except Exception as exc:
            logger.exception('Error en purgar la moderació')
            raise CommandError('Error en purgar la moderació') from exc
        self.stdout.write(f"Denúncies purgades: {purged['reports']}")
        self.stdout.write(f"Avisos purgats: {purged['notices']}")
        self.stdout.write(f'Proves purgades: {evidence}')
        self.stdout.write(f'Mitjans retirats purgats: {media}')
