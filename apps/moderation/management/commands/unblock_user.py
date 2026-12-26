"""
Desbloqueja un usuari (fals positiu de la llista de hashes, recurs acceptat, o ús automatitzat que no ho era): cap
endpoint ho fa.

    python manage.py unblock_user <uid> [--reset-strikes]
    python manage.py unblock_user --list          # qui està bloquejat ara per ús automatitzat, i fins quan

Treu tant el bloqueig de la moderació com l'automàtic del límit de peticions. Els *strikes* es conserven si no s'indica
`--reset-strikes`: amb 3 o més, el pròxim el torna a bloquejar. No resol cap denúncia ni crea cap avís. Queda registrat
a l'auditoria. El bloqueig automàtic és a Upstash: cal el mateix `SECRET_KEY` i les mateixes `UPSTASH_*` que l'API.
"""
from datetime import datetime, timedelta, timezone

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone as django_timezone

from apps.accounts import services as account_services
from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.core import rate_limit
from apps.core.rls import system_context
from apps.core.timezone_utils import isoformat_madrid


class Command(BaseCommand):
    help = "Desbloqueja un usuari bloquejat per la moderació o per un ús automatitzat"

    def add_arguments(self, parser):
        parser.add_argument('uid', nargs='?', help="UID de Firebase de l'usuari")
        parser.add_argument('--reset-strikes', action='store_true', help='Posa també els strikes a 0')
        parser.add_argument('--list', action='store_true', help='Llista els bloquejos automàtics vigents')

    def handle(self, *args, **options):
        if options['list']:
            return self._list()
        uid, reset_strikes = options['uid'], options['reset_strikes']
        if not uid:
            raise CommandError("Cal l'UID, o --list")
        if not account_services.set_blocked(uid, False, reset_strikes=reset_strikes):
            raise CommandError("L'usuari no existeix")
        audit.audit_log_service.log('system', audit.ACTION_USER_UNBLOCKED, 'user', uid,
                                    {'reset_strikes': reset_strikes})
        try:
            if rate_limit.unblock(uid):
                audit.audit_log_service.log('system', audit.ACTION_USER_RATE_UNBLOCKED, 'user', uid)
            else:
                self.stdout.write("No tenia cap bloqueig automàtic (amb un `SECRET_KEY` diferent del de l'API no es "
                                  "trobaria)")
        except rate_limit.UpstashUnavailable:
            self.stderr.write("Upstash no respon o no està configurat: el bloqueig automàtic, si n'hi ha, no s'ha tret")
        self.stdout.write('Usuari desbloquejat')

    def _list(self):
        since = django_timezone.now() - timedelta(hours=max(rate_limit.BLOCK_HOURS))
        with system_context():
            uids = list(AuditLog.objects.filter(action=audit.ACTION_USER_RATE_BLOCKED, created_at__gt=since)
                        .values_list('subject_id', flat=True).distinct())
        try:
            blocked = rate_limit.blocked_until(uids)
        except rate_limit.UpstashUnavailable:
            raise CommandError('Upstash no respon o no està configurat')
        for uid, until in blocked.items():
            self.stdout.write(f'{uid}  fins a {isoformat_madrid(datetime.fromtimestamp(until / 1000, timezone.utc))}')
        self.stdout.write(f'{len(blocked)} usuaris bloquejats')
