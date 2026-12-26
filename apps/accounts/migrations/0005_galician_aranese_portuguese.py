"""Afegeix el gallec, l'aranès (`oc`) i el portuguès al catàleg d'idiomes: sense la fila, el perfil rep un 400."""
from django.db import migrations

from apps.core.migration_utils import PostgresRunSQL


class Migration(migrations.Migration):

    dependencies = [('accounts', '0004_basque_language')]

    # La reversa conserva les files: el codi anterior les accepta i pot haver-hi usuaris que ja les facin servir.
    operations = [PostgresRunSQL("INSERT INTO users.languages (code) VALUES ('gl'), ('oc'), ('pt') ON CONFLICT DO NOTHING",
                                 migrations.RunSQL.noop)]
