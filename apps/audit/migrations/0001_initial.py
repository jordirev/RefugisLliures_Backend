import apps.core.db_functions
import datetime
import django.db.models.deletion
import django.db.models.expressions
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql
from apps.core.rls import create_policy_sql

TABLE = 'audit.audit_logs'

METADATA_CHECK = 'audit_logs_metadata_ck'
FOREIGN_KEYS = [
    ('actor_uid', 'users.users', 'uid'),
    ('subject_uid', 'users.users', 'uid'),
]


def _fk_name(column):
    return f'audit_logs_{column}_fk'


POLICIES = [
    # `SELECT` propi: l'`INSERT ... RETURNING` de Django també passa per aquesta política
    create_policy_sql('audit_select', TABLE, 'SELECT', using='actor_uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql('audit_insert', TABLE, 'INSERT', with_check='actor_uid = {U} OR {SYS}'),
    create_policy_sql('audit_delete', TABLE, 'DELETE', using='{SYS}'),
]

FORWARD_SQL = [
    f"ALTER TABLE {TABLE} ADD CONSTRAINT {METADATA_CHECK} "
    "CHECK (jsonb_typeof(metadata) = 'object' AND pg_column_size(metadata) < 16384)",
    *[f'ALTER TABLE {TABLE} ADD CONSTRAINT {_fk_name(c)} FOREIGN KEY ({c}) REFERENCES {rt} ({rc}) '
      f'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED' for c, rt, rc in FOREIGN_KEYS],
    enable_rls_sql(TABLE),
    *POLICIES,
    f'GRANT SELECT, INSERT, DELETE ON {TABLE} TO app',
]
REVERSE_SQL = [
    f'REVOKE ALL ON {TABLE} FROM app',
    *[drop_policy_sql(n, TABLE) for n in ('audit_delete', 'audit_insert', 'audit_select')],
    disable_rls_sql(TABLE),
    *[f'ALTER TABLE {TABLE} DROP CONSTRAINT {_fk_name(c)}' for c, _, _ in reversed(FOREIGN_KEYS)],
    f'ALTER TABLE {TABLE} DROP CONSTRAINT {METADATA_CHECK}',
]


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0002_user_lists'),
    ]

    operations = [
        migrations.CreateModel(
            name='AuditLog',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('action', models.CharField(max_length=48)),
                ('target_type', models.CharField(blank=True, max_length=32, null=True)),
                ('target_id', models.CharField(blank=True, max_length=500, null=True)),
                ('metadata', models.JSONField(db_default=models.Value({}, output_field=models.JSONField()))),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('expire_at', models.DateTimeField(db_default=django.db.models.expressions.CombinedExpression(apps.core.db_functions.TransactionNow(), '+', models.Value(datetime.timedelta(days=365))))),
                ('legal_hold', models.BooleanField(db_default=False)),
                ('actor', models.ForeignKey(blank=True, db_column='actor_uid', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('subject', models.ForeignKey(blank=True, db_column='subject_uid', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'audit"."audit_logs',
                'indexes': [models.Index(condition=models.Q(('legal_hold', False)), fields=['expire_at'], name='audit_logs_expire_idx'), models.Index(fields=['actor', '-created_at'], name='audit_logs_actor_idx'), models.Index(condition=models.Q(('subject__isnull', False)), fields=['subject'], name='audit_logs_subject_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(('action__regex', '^[a-z_]+\\.[a-z_]+$')), name='audit_logs_action_ck'), models.CheckConstraint(condition=models.Q(('expire_at__gt', models.F('created_at'))), name='audit_logs_expire_ck')],
            },
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
