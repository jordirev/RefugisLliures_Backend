import django.db.models.deletion
import apps.core.db_functions
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql
from apps.core.rls import create_policy_sql

LISTS = [
    ('users.user_favourite_refuges', 'favourites_pk', 'user_favourite_refuges', 'fav', 'user_uid = {U} OR {SYS}'),
    ('users.user_visited_refuges', 'visited_pk', 'user_visited_refuges', 'visited',
     'user_uid = {U} OR {ADM} OR {SYS}'),
]

FORWARD_SQL = []
REVERSE_SQL = []
for _table, _pk, _fk, _prefix, _read in LISTS:
    FORWARD_SQL += [
        f'ALTER TABLE {_table} RENAME CONSTRAINT {_fk}_pkey TO {_pk}',
        f'ALTER TABLE {_table} ADD CONSTRAINT {_fk}_user_uid_fk FOREIGN KEY (user_uid) '
        f'REFERENCES users.users (uid) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
        f'ALTER TABLE {_table} ADD CONSTRAINT {_fk}_refuge_id_fk FOREIGN KEY (refuge_id) '
        f'REFERENCES refuges.refuges (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
        enable_rls_sql(_table),
        create_policy_sql(f'{_prefix}_select', _table, 'SELECT', using=_read),
        create_policy_sql(f'{_prefix}_insert', _table, 'INSERT', with_check='user_uid = {U} OR {SYS}'),
        create_policy_sql(f'{_prefix}_delete', _table, 'DELETE', using='user_uid = {U} OR {SYS}'),
        f'GRANT SELECT, INSERT, DELETE ON {_table} TO app',
    ]
    REVERSE_SQL = [
        f'REVOKE ALL ON {_table} FROM app',
        drop_policy_sql(f'{_prefix}_delete', _table),
        drop_policy_sql(f'{_prefix}_insert', _table),
        drop_policy_sql(f'{_prefix}_select', _table),
        disable_rls_sql(_table),
        f'ALTER TABLE {_table} DROP CONSTRAINT {_fk}_refuge_id_fk',
        f'ALTER TABLE {_table} DROP CONSTRAINT {_fk}_user_uid_fk',
        f'ALTER TABLE {_table} RENAME CONSTRAINT {_pk} TO {_fk}_pkey',
    ] + REVERSE_SQL


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0001_initial'),
        ('refuges', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='FavouriteRefuge',
            fields=[
                ('pk', models.CompositePrimaryKey('user', 'refuge', blank=True, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('refuge', models.ForeignKey(db_column='refuge_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
                ('user', models.ForeignKey(db_column='user_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'users"."user_favourite_refuges',
                'indexes': [models.Index(fields=['user', '-created_at', 'refuge'], name='favourites_user_created_idx'), models.Index(fields=['refuge'], name='favourites_refuge_idx')],
            },
        ),
        migrations.CreateModel(
            name='VisitedRefuge',
            fields=[
                ('pk', models.CompositePrimaryKey('user', 'refuge', blank=True, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('refuge', models.ForeignKey(db_column='refuge_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
                ('user', models.ForeignKey(db_column='user_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'users"."user_visited_refuges',
                'indexes': [models.Index(fields=['user', '-created_at', 'refuge'], name='visited_user_created_idx'), models.Index(fields=['refuge', 'user'], name='visited_refuge_user_idx')],
            },
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
