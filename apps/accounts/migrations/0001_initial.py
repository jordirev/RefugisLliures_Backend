import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.datetime
import django.db.models.functions.text
import django.db.models.lookups
from django.db import migrations, models

from apps.core.migration_utils import (
    DropDjangoLikeIndexes, PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql)
from apps.core.rls import create_policy_sql


LANGUAGES = ('ca', 'es', 'en', 'fr')

USERS_POLICIES = [
    create_policy_sql('users_select', 'users.users', 'SELECT', using='uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql(
        'users_insert', 'users.users', 'INSERT',
        with_check='(uid = {U} AND moderation_strikes = 0 AND NOT is_blocked AND blocked_reason IS NULL '
                   'AND blocked_at IS NULL) OR {SYS}'),
    create_policy_sql('users_update', 'users.users', 'UPDATE', using='uid = {U} OR {ADM} OR {SYS}',
                      with_check='uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql('users_delete', 'users.users', 'DELETE', using='uid = {U} OR {SYS}'),
]

PROFILE_POLICIES = [
    create_policy_sql('upp_select', 'users.user_public_profiles', 'SELECT', using='true'),
    create_policy_sql('upp_insert', 'users.user_public_profiles', 'INSERT', with_check='uid = {U} OR {SYS}'),
    create_policy_sql('upp_update', 'users.user_public_profiles', 'UPDATE', using='uid = {U} OR {SYS}',
                      with_check='uid = {U} OR {SYS}'),
]

AVATAR_POLICIES = [
    create_policy_sql('avatars_select', 'users.user_avatars', 'SELECT', using='true'),
    create_policy_sql('avatars_insert', 'users.user_avatars', 'INSERT', with_check='user_uid = {U} OR {SYS}'),
    create_policy_sql('avatars_delete', 'users.user_avatars', 'DELETE', using='user_uid = {U} OR {ADM} OR {SYS}'),
]

GUARD_FUNCTION = """CREATE FUNCTION users.fn_users_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT (core.is_admin() OR core.is_system()) AND (
       NEW.uid IS DISTINCT FROM OLD.uid
    OR NEW.created_at IS DISTINCT FROM OLD.created_at
    OR NEW.moderation_strikes IS DISTINCT FROM OLD.moderation_strikes
    OR NEW.is_blocked IS DISTINCT FROM OLD.is_blocked
    OR NEW.blocked_reason IS DISTINCT FROM OLD.blocked_reason
    OR NEW.blocked_at IS DISTINCT FROM OLD.blocked_at) THEN
    RAISE EXCEPTION 'users: columna de moderació/immutable només modificable per admin/sistema'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$"""

TABLES = ['users.languages', 'users.users', 'users.user_public_profiles', 'users.user_avatars']

FORWARD_SQL = [
    'INSERT INTO users.languages (code) VALUES ' + ', '.join(f"('{c}')" for c in LANGUAGES),
    'ALTER TABLE users.users ADD CONSTRAINT users_language_fk '
    'FOREIGN KEY (language) REFERENCES users.languages (code) ON DELETE RESTRICT',
    'ALTER TABLE users.user_public_profiles ADD CONSTRAINT user_public_profiles_uid_fk '
    'FOREIGN KEY (uid) REFERENCES users.users (uid) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    'ALTER TABLE users.user_avatars ADD CONSTRAINT user_avatars_user_uid_fk '
    'FOREIGN KEY (user_uid) REFERENCES users.users (uid) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    *[enable_rls_sql(t) for t in TABLES],
    create_policy_sql('languages_select', 'users.languages', 'SELECT', using='true'),
    *USERS_POLICIES,
    *PROFILE_POLICIES,
    *AVATAR_POLICIES,
    GUARD_FUNCTION,
    'CREATE TRIGGER users_guard BEFORE UPDATE ON users.users FOR EACH ROW EXECUTE FUNCTION users.fn_users_guard()',
    'GRANT SELECT ON users.languages TO app',
    'GRANT SELECT, INSERT, UPDATE, DELETE ON users.users TO app',
    'GRANT SELECT, INSERT, UPDATE ON users.user_public_profiles TO app',
    'GRANT SELECT, INSERT, DELETE ON users.user_avatars TO app',
]

REVERSE_SQL = [
    *[f'REVOKE ALL ON {t} FROM app' for t in reversed(TABLES)],
    'DROP TRIGGER IF EXISTS users_guard ON users.users',
    'DROP FUNCTION IF EXISTS users.fn_users_guard()',
    *[drop_policy_sql(n, 'users.user_avatars') for n in ('avatars_delete', 'avatars_insert', 'avatars_select')],
    *[drop_policy_sql(n, 'users.user_public_profiles') for n in ('upp_update', 'upp_insert', 'upp_select')],
    *[drop_policy_sql(n, 'users.users') for n in ('users_delete', 'users_update', 'users_insert', 'users_select')],
    drop_policy_sql('languages_select', 'users.languages'),
    *[disable_rls_sql(t) for t in reversed(TABLES)],
    'ALTER TABLE users.user_avatars DROP CONSTRAINT user_avatars_user_uid_fk',
    'ALTER TABLE users.user_public_profiles DROP CONSTRAINT user_public_profiles_uid_fk',
    'ALTER TABLE users.users DROP CONSTRAINT users_language_fk',
    'DELETE FROM users.languages',
]


class Migration(migrations.Migration):

    initial = True

    dependencies = [('core', '0001_initial')]

    operations = [
        migrations.CreateModel(
            name='Language',
            fields=[
                ('code', models.CharField(max_length=8, primary_key=True, serialize=False)),
            ],
            options={
                'db_table': 'users"."languages',
                'constraints': [models.CheckConstraint(condition=models.Q(('code__regex', '^[a-z]{2}(-[a-z0-9]{2,4})?$')), name='languages_code_ck')],
            },
        ),
        migrations.CreateModel(
            name='UserAccount',
            fields=[
                ('uid', models.CharField(max_length=128, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('age_confirmed_at', models.DateTimeField(blank=True, null=True)),
                ('age_threshold', models.SmallIntegerField(blank=True, null=True)),
                ('moderation_strikes', models.SmallIntegerField(db_default=0)),
                ('is_blocked', models.BooleanField(db_default=False)),
                ('blocked_reason', models.CharField(blank=True, max_length=32, null=True)),
                ('blocked_at', models.DateTimeField(blank=True, null=True)),
                ('language', models.ForeignKey(db_column='language', db_constraint=False, db_default='en', db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.language')),
            ],
            options={
                'db_table': 'users"."users',
            },
        ),
        migrations.CreateModel(
            name='UserAvatar',
            fields=[
                ('key', models.TextField(primary_key=True, serialize=False)),
                ('thumb_key', models.TextField(blank=True, null=True)),
                ('content_type', models.CharField(max_length=100)),
                ('width', models.IntegerField(blank=True, null=True)),
                ('height', models.IntegerField(blank=True, null=True)),
                ('size_bytes', models.BigIntegerField(blank=True, null=True)),
                ('blurhash', models.CharField(blank=True, max_length=100, null=True)),
                ('uploaded_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('user', models.ForeignKey(db_column='user_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'users"."user_avatars',
            },
        ),
        migrations.CreateModel(
            name='UserPublicProfile',
            fields=[
                ('user', models.OneToOneField(db_column='uid', db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, primary_key=True, related_name='public_profile', serialize=False, to='accounts.useraccount')),
                ('username', models.CharField(blank=True, db_default='', max_length=255)),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'users"."user_public_profiles',
                'constraints': [models.CheckConstraint(condition=models.Q(('username', ''), django.db.models.lookups.GreaterThanOrEqual(django.db.models.functions.text.Length(django.db.models.functions.text.Trim('username')), 2), _connector='OR'), name='upp_username_ck')],
            },
        ),
        migrations.AddIndex(
            model_name='useraccount',
            index=models.Index(fields=['language'], name='users_language_idx'),
        ),
        migrations.AddConstraint(
            model_name='useraccount',
            constraint=models.CheckConstraint(condition=models.Q(django.db.models.lookups.GreaterThanOrEqual(django.db.models.functions.text.Length('uid'), 1), models.Q(('uid__in', ['system', 'unknown']), _negated=True)), name='users_uid_ck'),
        ),
        migrations.AddConstraint(
            model_name='useraccount',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('age_confirmed_at__isnull', True), ('age_threshold__isnull', True)), models.Q(('age_confirmed_at__isnull', False), ('age_threshold__isnull', False)), _connector='OR'), name='users_age_pair_ck'),
        ),
        migrations.AddConstraint(
            model_name='useraccount',
            constraint=models.CheckConstraint(condition=models.Q(('age_threshold__isnull', True), models.Q(('age_threshold__gte', 13), ('age_threshold__lte', 21)), _connector='OR'), name='users_age_threshold_ck'),
        ),
        migrations.AddConstraint(
            model_name='useraccount',
            constraint=models.CheckConstraint(condition=models.Q(('moderation_strikes__gte', 0)), name='users_strikes_ck'),
        ),
        migrations.AddConstraint(
            model_name='useraccount',
            constraint=models.CheckConstraint(condition=models.Q(('is_blocked', True), models.Q(('blocked_at__isnull', True), ('blocked_reason__isnull', True)), _connector='OR'), name='users_blocked_ck'),
        ),
        migrations.AddConstraint(
            model_name='useraccount',
            constraint=models.CheckConstraint(condition=models.Q(('blocked_reason__isnull', True), ('blocked_reason__in', ['csam_confirmed', 'strikes', 'moderation_hash_match']), _connector='OR'), name='users_blocked_reason_ck'),
        ),
        migrations.AddConstraint(
            model_name='useravatar',
            constraint=models.CheckConstraint(condition=django.db.models.expressions.NegatedExpression(django.db.models.lookups.Exact(django.db.models.functions.text.Trim('key'), models.Value(''))), name='user_avatars_key_ck'),
        ),
        migrations.AddConstraint(
            model_name='useravatar',
            constraint=models.CheckConstraint(condition=models.Q(('thumb_key__isnull', True), models.Q(('thumb_key', models.F('key')), _negated=True), _connector='OR'), name='user_avatars_thumb_ck'),
        ),
        migrations.AddConstraint(
            model_name='useravatar',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('width__isnull', True), ('width__gt', 0), _connector='OR'), models.Q(('height__isnull', True), ('height__gt', 0), _connector='OR'), models.Q(('size_bytes__isnull', True), ('size_bytes__gt', 0), _connector='OR')), name='user_avatars_dims_ck'),
        ),
        migrations.AddConstraint(
            model_name='useravatar',
            constraint=models.UniqueConstraint(fields=('user',), name='user_avatars_user_uq'),
        ),
        migrations.AddConstraint(
            model_name='useravatar',
            constraint=models.UniqueConstraint(condition=models.Q(('thumb_key__isnull', False)), fields=('thumb_key',), name='user_avatars_thumb_key_uq'),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
        DropDjangoLikeIndexes([
            ('users', 'languages_code_cb780636_like', 'languages', 'code', 'varchar_pattern_ops'),
            ('users', 'users_uid_29f50fbe_like', 'users', 'uid', 'varchar_pattern_ops'),
            ('users', 'user_avatars_key_499929bb_like', 'user_avatars', 'key', 'text_pattern_ops'),
            ('users', 'user_public_profiles_uid_99a21b51_like', 'user_public_profiles', 'uid', 'varchar_pattern_ops'),
        ]),
    ]
