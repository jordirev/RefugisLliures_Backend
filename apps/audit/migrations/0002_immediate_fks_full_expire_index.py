"""
FK immediates i índex de caducitat sencer (docs/design/postgres-schema.md §2.24).

- Les FK passen a `INITIALLY IMMEDIATE`: un actor inexistent falla a l'`INSERT`, sense `SET CONSTRAINTS`. Continuen
  `DEFERRABLE` a propòsit: el codi anterior les alternava amb `SET CONSTRAINTS ... DEFERRED`, que amb `NOT DEFERRABLE`
  fallaria i perdria totes les entrades. Així la migració i el codi es poden desplegar en qualsevol ordre.
- `audit_logs_expire_idx` deixa de ser parcial: `expire_at` ja du el termini de cada fila (també les `legal_hold`).

SQL pla per a l'índex: el `DROP INDEX` de Django no porta schema i aquí no faria res (§6.5).
"""
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL

TABLE = 'audit.audit_logs'
FOREIGN_KEYS = ('audit_logs_actor_uid_fk', 'audit_logs_subject_uid_fk')
INDEX = 'audit_logs_expire_idx'

FK_FORWARD_SQL = [f'ALTER TABLE {TABLE} ALTER CONSTRAINT {fk} DEFERRABLE INITIALLY IMMEDIATE' for fk in FOREIGN_KEYS]
FK_REVERSE_SQL = [f'ALTER TABLE {TABLE} ALTER CONSTRAINT {fk} DEFERRABLE INITIALLY DEFERRED' for fk in FOREIGN_KEYS]
INDEX_FORWARD_SQL = [f'DROP INDEX audit.{INDEX}', f'CREATE INDEX {INDEX} ON {TABLE} (expire_at)']
INDEX_REVERSE_SQL = [f'DROP INDEX audit.{INDEX}', f'CREATE INDEX {INDEX} ON {TABLE} (expire_at) WHERE NOT legal_hold']


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0001_initial'),
    ]

    operations = [
        PostgresRunSQL(sql=FK_FORWARD_SQL, reverse_sql=FK_REVERSE_SQL),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveIndex(model_name='auditlog', name=INDEX),
                migrations.AddIndex(model_name='auditlog', index=models.Index(fields=['expire_at'], name=INDEX)),
            ],
            database_operations=[PostgresRunSQL(sql=INDEX_FORWARD_SQL, reverse_sql=INDEX_REVERSE_SQL)],
        ),
    ]
