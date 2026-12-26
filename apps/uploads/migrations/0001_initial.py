import apps.core.db_functions
import datetime
import django.db.models.deletion
import django.db.models.expressions
from django.db import migrations, models

from apps.core.migration_utils import (
    DropDjangoLikeIndexes, PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql)
from apps.core.rls import create_policy_sql

TABLE = 'moderation.upload_intents'

FOREIGN_KEYS = [
    ('user_uid', 'users.users', 'uid'),
    ('refuge_id', 'refuges.refuges', 'id'),
    ('experience_id', 'activity.experiences', 'id'),
]


def _fk_name(column):
    return f'upload_intents_{column}_fk'


POLICIES = [
    create_policy_sql('intents_select', TABLE, 'SELECT', using='user_uid = {U} OR {SYS}'),
    create_policy_sql(
        'intents_insert', TABLE, 'INSERT',
        with_check="(user_uid = {U} AND status = 'pending' AND (experience_id IS NULL OR {ADM} OR EXISTS ("
                   "SELECT 1 FROM activity.experiences e WHERE e.id = experience_id AND e.creator_uid = {U}))) "
                   "OR {SYS}"),
    create_policy_sql('intents_update', TABLE, 'UPDATE', using='user_uid = {U} OR {SYS}',
                      with_check='user_uid = {U} OR {SYS}'),
    create_policy_sql('intents_delete', TABLE, 'DELETE', using='{SYS}'),
]

FORWARD_SQL = [
    *[f'ALTER TABLE {TABLE} ADD CONSTRAINT {_fk_name(c)} FOREIGN KEY ({c}) REFERENCES {rt} ({rc}) '
      f'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED' for c, rt, rc in FOREIGN_KEYS],
    enable_rls_sql(TABLE),
    *POLICIES,
    f'GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLE} TO app',
]
REVERSE_SQL = [
    f'REVOKE ALL ON {TABLE} FROM app',
    *[drop_policy_sql(n, TABLE) for n in ('intents_delete', 'intents_update', 'intents_insert', 'intents_select')],
    disable_rls_sql(TABLE),
    *[f'ALTER TABLE {TABLE} DROP CONSTRAINT {_fk_name(c)}' for c, _, _ in reversed(FOREIGN_KEYS)],
]


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0002_user_lists'),
        ('experiences', '0001_initial'),
        ('refuges', '0002_refuge_media_experience'),
    ]

    operations = [
        migrations.CreateModel(
            name='UploadIntent',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('target', models.CharField(choices=[('refuge', 'Refuge'), ('experience', 'Experience'), ('avatar', 'Avatar')], max_length=10)),
                ('content_type', models.CharField(max_length=100)),
                ('size', models.BigIntegerField()),
                ('quarantine_key', models.TextField(unique=True)),
                ('status', models.CharField(choices=[('pending', 'Pending'), ('confirmed', 'Confirmed'), ('failed', 'Failed')], db_default='pending', max_length=9)),
                ('rights_confirmed_at', models.DateTimeField()),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('expire_at', models.DateTimeField(db_default=django.db.models.expressions.CombinedExpression(apps.core.db_functions.TransactionNow(), '+', models.Value(datetime.timedelta(days=1))))),
                ('result_key', models.TextField(blank=True, null=True)),
                ('failure_reason', models.CharField(blank=True, choices=[('missing_object', 'Missing Object'), ('too_large', 'Too Large'), ('invalid_type', 'Invalid Type'), ('processing_error', 'Processing Error'), ('moderation_blocked', 'Moderation Blocked')], max_length=24, null=True)),
                ('experience', models.ForeignKey(blank=True, db_column='experience_id', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='experiences.experience')),
                ('refuge', models.ForeignKey(blank=True, db_column='refuge_id', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
                ('user', models.ForeignKey(db_column='user_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'moderation"."upload_intents',
                'indexes': [models.Index(fields=['expire_at'], name='upload_intents_expire_idx'), models.Index(fields=['user', '-created_at'], name='upload_intents_user_idx'), models.Index(condition=models.Q(('refuge__isnull', False)), fields=['refuge'], name='upload_intents_refuge_idx'), models.Index(condition=models.Q(('experience__isnull', False)), fields=['experience'], name='upload_intents_experience_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(('target__in', ['refuge', 'experience', 'avatar'])), name='upload_intents_target_ck'), models.CheckConstraint(condition=models.Q(('status__in', ['pending', 'confirmed', 'failed'])), name='upload_intents_status_ck'), models.CheckConstraint(condition=models.Q(('failure_reason__isnull', True), ('failure_reason__in', ['missing_object', 'too_large', 'invalid_type', 'processing_error', 'moderation_blocked']), _connector='OR'), name='upload_intents_failure_reason_ck'), models.CheckConstraint(condition=models.Q(('size__gt', 0)), name='upload_intents_size_ck'), models.CheckConstraint(condition=models.Q(models.Q(('target', 'avatar'), ('refuge__isnull', True), ('experience__isnull', True)), models.Q(('target', 'refuge'), ('refuge__isnull', False), ('experience__isnull', True)), models.Q(('target', 'experience'), ('refuge__isnull', False), ('experience__isnull', False)), _connector='OR'), name='upload_intents_shape_ck'), models.CheckConstraint(condition=models.Q(models.Q(models.Q(('status', 'confirmed'), ('result_key__isnull', False)), models.Q(models.Q(('status', 'confirmed'), _negated=True), ('result_key__isnull', True)), _connector='OR'), models.Q(models.Q(('status', 'failed'), ('failure_reason__isnull', False)), models.Q(models.Q(('status', 'failed'), _negated=True), ('failure_reason__isnull', True)), _connector='OR')), name='upload_intents_state_ck'), models.CheckConstraint(condition=models.Q(('expire_at__gt', models.F('created_at'))), name='upload_intents_expire_ck')],
            },
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
        DropDjangoLikeIndexes([
            ('moderation', 'upload_intents_quarantine_key_ce655c62_like', 'upload_intents', 'quarantine_key',
             'text_pattern_ops'),
        ]),
    ]
