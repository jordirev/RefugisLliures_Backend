"""
`visited_on` als refugis visitats: dia de l'última visita coneguda, `NULL` si no se sap (docs/design/postgres-schema.md
§2.4). Tornar a marcar un refugi hi pot posar una data més recent, i per això `app` hi pot fer `UPDATE`, només d'aquesta
columna i de les files pròpies.
"""
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, create_policy_sql, drop_policy_sql

VISITED = 'users.user_visited_refuges'

FORWARD_SQL = [
    create_policy_sql('visited_update', VISITED, 'UPDATE', using='user_uid = {U} OR {SYS}',
                      with_check='user_uid = {U} OR {SYS}'),
    f'GRANT UPDATE (visited_on) ON {VISITED} TO app',
]
REVERSE_SQL = [
    f'REVOKE UPDATE (visited_on) ON {VISITED} FROM app',
    drop_policy_sql('visited_update', VISITED),
]


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0002_user_lists'),
    ]

    operations = [
        migrations.AddField(
            model_name='visitedrefuge',
            name='visited_on',
            field=models.DateField(blank=True, null=True),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
