import apps.core.db_functions
import django.db.models.deletion
import django.db.models.lookups
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql
from apps.core.rls import create_policy_sql

TABLE = 'proposals.refuge_proposals'
PAYLOAD_KEYS = ('name', 'coord', 'altitude', 'places', 'info_comp', 'description', 'links', 'type', 'region',
                'departement', 'condition')

FOREIGN_KEYS = [
    ('refuge_id', 'refuges.refuges', 'id'),
    ('creator_uid', 'users.users', 'uid'),
    ('reviewer_uid', 'users.users', 'uid'),
]
JSONB_CHECKS = {
    'refuge_proposals_shape_ck': (
        "(action = 'create' AND payload IS NOT NULL AND refuge_snapshot IS NULL "
        "AND jsonb_typeof(payload) = 'object' AND payload ? 'name' AND payload ? 'coord' "
        "AND jsonb_typeof(payload->'name') = 'string' AND btrim(payload->>'name') <> '') "
        "OR (action = 'update' AND payload IS NOT NULL AND refuge_snapshot IS NOT NULL "
        "AND jsonb_typeof(payload) = 'object' AND payload <> '{}'::jsonb) "
        "OR (action = 'delete' AND payload IS NULL AND refuge_snapshot IS NOT NULL)"),
    'refuge_proposals_refuge_ref_ck': (
        "(action = 'create' AND (refuge_id IS NULL OR status = 'approved')) "
        "OR (action IN ('update', 'delete') AND (refuge_id IS NOT NULL OR status <> 'pending'))"),
    'refuge_proposals_review_ck': (
        "(status = 'pending' AND reviewer_uid IS NULL AND reviewed_at IS NULL AND rejection_reason IS NULL) "
        "OR (status = 'approved' AND reviewed_at IS NOT NULL AND rejection_reason IS NULL) "
        "OR (status = 'rejected' AND reviewed_at IS NOT NULL)"),
    'refuge_proposals_payload_keys_ck': (
        "payload IS NULL OR jsonb_typeof(payload) <> 'object' OR (payload - ARRAY["
        + ', '.join(f"'{k}'" for k in PAYLOAD_KEYS) + "]) = '{}'::jsonb"),
    'refuge_proposals_payload_coord_ck': (
        "payload IS NULL OR NOT (payload ? 'coord') OR "
        "(jsonb_typeof(payload->'coord') = 'object' AND payload->'coord' ?& ARRAY['lat', 'long'])"),
    'refuge_proposals_size_ck': "pg_column_size(payload) < 65536 AND pg_column_size(refuge_snapshot) < 65536",
}
CATALOG = (('refuges.refuges', 'refuges'), ('refuges.refuge_amenities', 'amen'), ('refuges.refuge_links', 'links'))
WRITERS = '{ADM} OR {SYS}'


def _fk_name(column):
    return f'refuge_proposals_{column}_fk'


FORWARD_SQL = [
    *[f'ALTER TABLE {TABLE} ADD CONSTRAINT {name} CHECK ({expr})' for name, expr in JSONB_CHECKS.items()],
    *[f'ALTER TABLE {TABLE} ADD CONSTRAINT {_fk_name(c)} FOREIGN KEY ({c}) REFERENCES {t} ({tc}) '
      f'ON DELETE SET NULL' for c, t, tc in FOREIGN_KEYS],
    enable_rls_sql(TABLE),
    create_policy_sql('proposals_select', TABLE, 'SELECT', using='creator_uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql('proposals_insert', TABLE, 'INSERT',
                      with_check="(creator_uid = {U} AND status = 'pending') OR {SYS}"),
    create_policy_sql('proposals_update', TABLE, 'UPDATE', using=WRITERS, with_check=WRITERS),
    f'GRANT SELECT, INSERT, UPDATE ON {TABLE} TO app',
]
REVERSE_SQL = [
    f'REVOKE ALL ON {TABLE} FROM app',
    drop_policy_sql('proposals_update', TABLE),
    drop_policy_sql('proposals_insert', TABLE),
    drop_policy_sql('proposals_select', TABLE),
    disable_rls_sql(TABLE),
    *[f'ALTER TABLE {TABLE} DROP CONSTRAINT {_fk_name(c)}' for c, _, _ in reversed(FOREIGN_KEYS)],
    *[f'ALTER TABLE {TABLE} DROP CONSTRAINT {name}' for name in reversed(JSONB_CHECKS)],
]
for _table, _prefix in CATALOG:
    FORWARD_SQL += [
        create_policy_sql(f'{_prefix}_insert', _table, 'INSERT', with_check=WRITERS),
        create_policy_sql(f'{_prefix}_update', _table, 'UPDATE', using=WRITERS, with_check=WRITERS),
        create_policy_sql(f'{_prefix}_delete', _table, 'DELETE', using=WRITERS),
        f'GRANT INSERT, UPDATE, DELETE ON {_table} TO app',
    ]
    REVERSE_SQL += [
        f'REVOKE INSERT, UPDATE, DELETE ON {_table} FROM app',
        drop_policy_sql(f'{_prefix}_delete', _table),
        drop_policy_sql(f'{_prefix}_update', _table),
        drop_policy_sql(f'{_prefix}_insert', _table),
    ]


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0002_user_lists'),
        ('refuges', '0002_refuge_media_experience'),
    ]

    operations = [
        migrations.CreateModel(
            name='RefugeProposal',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('action', models.CharField(choices=[('create', 'Create'), ('update', 'Update'), ('delete', 'Delete')], max_length=6)),
                ('status', models.CharField(choices=[('pending', 'Pending'), ('approved', 'Approved'), ('rejected', 'Rejected')], db_default='pending', max_length=8)),
                ('payload', models.JSONField(blank=True, null=True)),
                ('refuge_snapshot', models.JSONField(blank=True, null=True)),
                ('comment', models.TextField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('rejection_reason', models.TextField(blank=True, null=True)),
                ('creator', models.ForeignKey(blank=True, db_column='creator_uid', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('refuge', models.ForeignKey(blank=True, db_column='refuge_id', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
                ('reviewer', models.ForeignKey(blank=True, db_column='reviewer_uid', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'proposals"."refuge_proposals',
                'indexes': [models.Index(condition=models.Q(('status', 'pending')), fields=['-created_at', '-id'], name='proposals_pending_idx'), models.Index(fields=['status', '-created_at', '-id'], name='proposals_status_idx'), models.Index(fields=['creator', '-created_at', '-id'], name='proposals_creator_idx'), models.Index(fields=['refuge', 'status'], name='proposals_refuge_idx'), models.Index(condition=models.Q(('reviewer__isnull', False)), fields=['reviewer'], name='proposals_reviewer_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(('action__in', ['create', 'update', 'delete'])), name='refuge_proposals_action_ck'), models.CheckConstraint(condition=models.Q(('status__in', ['pending', 'approved', 'rejected'])), name='refuge_proposals_status_ck'), models.CheckConstraint(condition=models.Q(('comment__isnull', True), django.db.models.lookups.LessThanOrEqual(models.Func(models.F('comment'), function='char_length', output_field=models.IntegerField()), 4000), _connector='OR'), name='refuge_proposals_comment_ck'), models.CheckConstraint(condition=models.Q(('rejection_reason__isnull', True), django.db.models.lookups.LessThanOrEqual(models.Func(models.F('rejection_reason'), function='char_length', output_field=models.IntegerField()), 2000), _connector='OR'), name='refuge_proposals_reason_ck')],
            },
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
