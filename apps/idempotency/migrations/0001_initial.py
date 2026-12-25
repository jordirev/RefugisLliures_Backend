import datetime

import django.db.models.deletion
import django.db.models.expressions
from django.db import migrations, models

import apps.core.db_functions
from apps.core.migration_utils import PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql
from apps.core.rls import create_policy_sql

# ---------- SQL de la migració: FK real, RLS i grants (docs/design/postgres-schema.md §2.25) ----------

TABLE = 'users.idempotency_keys'
FK = 'idempotency_keys_user_uid_fk'

FORWARD_SQL = [
    f'ALTER TABLE {TABLE} RENAME CONSTRAINT idempotency_keys_pkey TO idempotency_keys_pk',
    # Immediata: si el compte s'està esborrant, l'error surt a l'`INSERT` i no al `COMMIT`, fora de la vista.
    f'ALTER TABLE {TABLE} ADD CONSTRAINT {FK} FOREIGN KEY (user_uid) REFERENCES users.users (uid) ON DELETE CASCADE',
    enable_rls_sql(TABLE),
    # Privada: ni un admin veu les respostes d'un altre. El sistema només la necessita per a la neteja.
    create_policy_sql('idempotency_select', TABLE, 'SELECT', using='user_uid = {U} OR {SYS}'),
    create_policy_sql('idempotency_insert', TABLE, 'INSERT', with_check='user_uid = {U}'),
    create_policy_sql('idempotency_delete', TABLE, 'DELETE', using='user_uid = {U} OR {SYS}'),
    # `FOR UPDATE SKIP LOCKED` de la neteja també passa per la política d'`UPDATE`. Cap columna es canvia mai.
    create_policy_sql('idempotency_update', TABLE, 'UPDATE', using='{SYS}', with_check='false'),
    f'GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO app',
]
REVERSE_SQL = [
    f'REVOKE ALL ON {TABLE} FROM app',
    *[drop_policy_sql(f'idempotency_{n}', TABLE) for n in ('update', 'delete', 'insert', 'select')],
    disable_rls_sql(TABLE),
    f'ALTER TABLE {TABLE} DROP CONSTRAINT {FK}',
    f'ALTER TABLE {TABLE} RENAME CONSTRAINT idempotency_keys_pk TO idempotency_keys_pkey',
]


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='IdempotencyKey',
            fields=[
                ('pk', models.CompositePrimaryKey('user', 'key', blank=True, editable=False, primary_key=True, serialize=False)),
                ('key', models.CharField(max_length=255)),
                ('request_hash', models.CharField(max_length=64)),
                ('response_status', models.PositiveSmallIntegerField()),
                ('response_body', models.JSONField()),
                ('expire_at', models.DateTimeField(db_default=django.db.models.expressions.CombinedExpression(apps.core.db_functions.TransactionNow(), '+', models.Value(datetime.timedelta(days=7))))),
                ('user', models.ForeignKey(db_column='user_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'users"."idempotency_keys',
                'indexes': [models.Index(fields=['expire_at'], name='idempotency_keys_expire_idx')],
            },
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
