"""
Desbloqueja un usuari (fals positiu de la llista de hashes, recurs acceptat): cap endpoint ho fa.

    python manage.py unblock_user <uid> [--reset-strikes]

Els *strikes* es conserven si no s'indica `--reset-strikes`: amb 3 o més, el pròxim el torna a bloquejar. No resol cap
denúncia ni crea cap avís. Queda registrat a l'auditoria (`moderation.user_unblocked`).
"""
from django.core.management.base import BaseCommand, CommandError

from apps.accounts import services as account_services
from apps.audit import services as audit


class Command(BaseCommand):
    help = 'Desbloqueja un usuari bloquejat per la moderació'

    def add_arguments(self, parser):
        parser.add_argument('uid', help="UID de Firebase de l'usuari")
        parser.add_argument('--reset-strikes', action='store_true', help='Posa també els strikes a 0')

    def handle(self, *args, **options):
        uid, reset_strikes = options['uid'], options['reset_strikes']
        if not account_services.set_blocked(uid, False, reset_strikes=reset_strikes):
            raise CommandError("L'usuari no existeix")
        audit.audit_log_service.log('system', audit.ACTION_USER_UNBLOCKED, 'user', uid,
                                    {'reset_strikes': reset_strikes})
        self.stdout.write('Usuari desbloquejat')
