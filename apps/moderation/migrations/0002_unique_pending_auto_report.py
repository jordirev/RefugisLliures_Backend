"""
Una denúncia automàtica **pendent** per mitjà (docs/design/postgres-schema.md §2.20): la resolta ja no impedeix que el
mitjà torni a la cua d'admin quan s'esborra un altre denunciant (§8.4 pas 2).

SQL pla: el `DROP INDEX` de Django no porta schema i aquí no faria res (§6.5). La reversa falla en veu alta si ja
hi ha dues automàtiques del mateix mitjà: cal decidir a mà quina es conserva.
"""
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL

NAME = 'media_reports_unique_auto_uq'
DROP_SQL = f'DROP INDEX moderation.{NAME}'
CREATE_SQL = (f'CREATE UNIQUE INDEX {NAME} ON moderation.media_reports (refuge_id, media_key) NULLS NOT DISTINCT '
              "WHERE source = 'automatic'")

FORWARD_SQL = [DROP_SQL, f"{CREATE_SQL} AND status = 'pending'"]
REVERSE_SQL = [DROP_SQL, CREATE_SQL]


class Migration(migrations.Migration):

    dependencies = [
        ('moderation', '0001_initial'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveConstraint(model_name='mediareport', name=NAME),
                migrations.AddConstraint(
                    model_name='mediareport',
                    constraint=models.UniqueConstraint(
                        condition=models.Q(('source', 'automatic'), ('status', 'pending')),
                        fields=('refuge', 'media_key'), name=NAME, nulls_distinct=False),
                ),
            ],
            database_operations=[PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL)],
        ),
    ]
