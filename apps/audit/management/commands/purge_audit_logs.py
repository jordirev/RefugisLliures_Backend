import logging

from django.core.management.base import BaseCommand, CommandError

from apps.audit import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Esborra les entrades d'auditoria caducades (365 dies; 5 anys si legal_hold)"

    def handle(self, *args, **options):
        try:
            purged = services.purge_expired()
        except Exception as exc:
            logger.exception("Error en purgar el registre d'auditoria")
            raise CommandError("Error en purgar el registre d'auditoria") from exc
        self.stdout.write(f"Entrades d'auditoria purgades: {purged}")
