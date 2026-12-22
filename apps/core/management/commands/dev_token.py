"""Token d'un usuari de les seeds per provar l'API a mà: `python manage.py dev_token admin` (docs/guides/e2e.md)."""
import requests
from django.core.management.base import BaseCommand, CommandError

from apps.core.e2e.services import AUTH_PORT
from apps.core.e2e.tokens import TokenProvider
from apps.core.seeding import seed_uid
from apps.core.seeds import USERS


class Command(BaseCommand):
    help = "Escriu un token de l'emulador local (1 h). Només val per a `python manage.py e2e --serve`."

    def add_arguments(self, parser):
        parser.add_argument('user', choices=sorted(USERS))

    def handle(self, *args, user, **options):
        tokens = TokenProvider(f'127.0.0.1:{AUTH_PORT}')
        try:
            tokens.register(seed_uid(user), admin=user == 'admin')
            self.stdout.write(tokens.token(seed_uid(user)))
        except requests.RequestException:
            raise CommandError("L'emulador no està engegat: executa abans `python manage.py e2e --serve`")
