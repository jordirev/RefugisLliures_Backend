"""Afegeix el basc (`eu`) al catàleg d'idiomes: sense la fila, un perfil amb `language: "eu"` rep un 400."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [('accounts', '0003_visited_on')]

    # La reversa conserva la fila: el codi anterior l'accepta i pot haver-hi usuaris que ja la facin servir.
    operations = [migrations.RunSQL("INSERT INTO users.languages (code) VALUES ('eu') ON CONFLICT DO NOTHING",
                                    migrations.RunSQL.noop)]
