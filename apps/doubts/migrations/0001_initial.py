import apps.core.db_functions
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.lookups
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql
from apps.core.rls import create_policy_sql

FOREIGN_KEYS = [
    ('activity.doubts', 'refuge_id', 'refuges.refuges', 'id'),
    ('activity.doubts', 'creator_uid', 'users.users', 'uid'),
    ('activity.answers', 'doubt_id', 'activity.doubts', 'id'),
    ('activity.answers', 'creator_uid', 'users.users', 'uid'),
]
TABLES = ['activity.doubts', 'activity.answers']


def _fk_name(table, column):
    return f"{table.split('.')[1]}_{column}_fk"


FORWARD_SQL = [
    *[f'ALTER TABLE {t} ADD CONSTRAINT {_fk_name(t, c)} FOREIGN KEY ({c}) REFERENCES {rt} ({rc}) '
      f'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED' for t, c, rt, rc in FOREIGN_KEYS],
    # El pare existeix i és del mateix dubte (Django 5.2 no té FK compostes). `MATCH SIMPLE`: amb
    # `parent_answer_id` NULL no es comprova res. En esborrar una resposta, la BD n'esborra tot el subarbre.
    'ALTER TABLE activity.answers ADD CONSTRAINT answers_parent_same_doubt_fk '
    'FOREIGN KEY (doubt_id, parent_answer_id) REFERENCES activity.answers (doubt_id, id) '
    'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    *[enable_rls_sql(t) for t in TABLES],
]
REVERSE_SQL = [
    *[disable_rls_sql(t) for t in reversed(TABLES)],
    'ALTER TABLE activity.answers DROP CONSTRAINT answers_parent_same_doubt_fk',
    *[f'ALTER TABLE {t} DROP CONSTRAINT {_fk_name(t, c)}' for t, c, _, _ in reversed(FOREIGN_KEYS)],
]

for _table, _prefix in (('activity.doubts', 'doubts'), ('activity.answers', 'answers')):
    FORWARD_SQL += [
        create_policy_sql(f'{_prefix}_select', _table, 'SELECT', using='true'),
        create_policy_sql(f'{_prefix}_insert', _table, 'INSERT', with_check='creator_uid = {U} OR {SYS}'),
        create_policy_sql(f'{_prefix}_delete', _table, 'DELETE', using='creator_uid = {U} OR {ADM} OR {SYS}'),
        f'GRANT SELECT, INSERT, DELETE ON {_table} TO app',
    ]
    REVERSE_SQL = [
        f'REVOKE ALL ON {_table} FROM app',
        drop_policy_sql(f'{_prefix}_delete', _table),
        drop_policy_sql(f'{_prefix}_insert', _table),
        drop_policy_sql(f'{_prefix}_select', _table),
    ] + REVERSE_SQL


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0002_user_lists'),
        ('refuges', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='Doubt',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('message', models.TextField()),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('creator', models.ForeignKey(db_column='creator_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('refuge', models.ForeignKey(db_column='refuge_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
            ],
            options={
                'db_table': 'activity"."doubts',
            },
        ),
        migrations.CreateModel(
            name='Answer',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('message', models.TextField()),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('creator', models.ForeignKey(db_column='creator_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('parent_answer', models.ForeignKey(blank=True, db_column='parent_answer_id', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='replies', to='doubts.answer')),
                ('doubt', models.ForeignKey(db_column='doubt_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='answers', to='doubts.doubt')),
            ],
            options={
                'db_table': 'activity"."answers',
            },
        ),
        migrations.AddIndex(
            model_name='doubt',
            index=models.Index(fields=['refuge', '-created_at', '-id'], name='doubts_refuge_idx'),
        ),
        migrations.AddIndex(
            model_name='doubt',
            index=models.Index(fields=['creator'], name='doubts_creator_idx'),
        ),
        migrations.AddConstraint(
            model_name='doubt',
            constraint=models.CheckConstraint(condition=models.Q(django.db.models.expressions.NegatedExpression(django.db.models.lookups.Exact(models.Func(models.F('message'), models.Value(' \t\n\r\x0c\x0b'), function='btrim', output_field=models.TextField()), models.Value(''))), django.db.models.lookups.LessThanOrEqual(models.Func(models.F('message'), function='char_length', output_field=models.IntegerField()), models.Value(2000))), name='doubts_message_ck'),
        ),
        migrations.AddIndex(
            model_name='answer',
            index=models.Index(fields=['doubt', 'created_at', 'id'], name='answers_doubt_created_idx'),
        ),
        migrations.AddIndex(
            model_name='answer',
            index=models.Index(fields=['doubt', 'parent_answer'], name='answers_doubt_parent_idx'),
        ),
        migrations.AddIndex(
            model_name='answer',
            index=models.Index(fields=['creator'], name='answers_creator_idx'),
        ),
        migrations.AddConstraint(
            model_name='answer',
            constraint=models.CheckConstraint(condition=models.Q(django.db.models.expressions.NegatedExpression(django.db.models.lookups.Exact(models.Func(models.F('message'), models.Value(' \t\n\r\x0c\x0b'), function='btrim', output_field=models.TextField()), models.Value(''))), django.db.models.lookups.LessThanOrEqual(models.Func(models.F('message'), function='char_length', output_field=models.IntegerField()), models.Value(2000))), name='answers_message_ck'),
        ),
        migrations.AddConstraint(
            model_name='answer',
            constraint=models.CheckConstraint(condition=models.Q(('parent_answer__isnull', True), models.Q(('parent_answer', models.F('id')), _negated=True), _connector='OR'), name='answers_not_self_parent_ck'),
        ),
        migrations.AddConstraint(
            model_name='answer',
            constraint=models.UniqueConstraint(fields=('doubt', 'id'), name='answers_doubt_id_uq'),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
