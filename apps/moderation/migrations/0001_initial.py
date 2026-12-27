import apps.core.db_functions
import apps.moderation.fields
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.lookups
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql
from apps.core.rls import create_policy_sql

REPORTS = 'moderation.media_reports'
NOTICES = 'moderation.moderation_notices'
BLOCKLIST = 'moderation.moderation_hash_blocklist'

FOREIGN_KEYS = [
    (REPORTS, 'refuge_id', 'refuges.refuges', 'id', 'CASCADE'),
    (REPORTS, 'reporter_uid', 'users.users', 'uid', 'CASCADE'),
    (REPORTS, 'media_creator_uid', 'users.users', 'uid', 'SET NULL'),
    (REPORTS, 'resolved_by', 'users.users', 'uid', 'SET NULL'),
    (NOTICES, 'user_uid', 'users.users', 'uid', 'CASCADE'),
    (NOTICES, 'refuge_id', 'refuges.refuges', 'id', 'SET NULL'),
    (NOTICES, 'report_id', REPORTS, 'id', 'SET NULL'),
]


def _fk_name(table, column):
    return f'{table.split(".")[1]}_{column}_fk'


POLICIES = [
    create_policy_sql('reports_select', REPORTS, 'SELECT', using='reporter_uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql('reports_insert', REPORTS, 'INSERT',
                      with_check="(reporter_uid = {U} AND source = 'user' AND status = 'pending') OR {SYS}"),
    create_policy_sql('reports_update', REPORTS, 'UPDATE', using='{ADM} OR {SYS}', with_check='{ADM} OR {SYS}'),
    create_policy_sql('reports_delete', REPORTS, 'DELETE', using='{SYS}'),
    create_policy_sql('notices_select', NOTICES, 'SELECT', using='user_uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql('notices_insert', NOTICES, 'INSERT', with_check='{ADM} OR {SYS}'),
    create_policy_sql('notices_delete', NOTICES, 'DELETE', using='{SYS}'),
]
POLICY_NAMES = [('reports_delete', REPORTS), ('reports_update', REPORTS), ('reports_insert', REPORTS),
                ('reports_select', REPORTS), ('notices_delete', NOTICES), ('notices_insert', NOTICES),
                ('notices_select', NOTICES)]

HASH_MATCH_FUNCTION = """CREATE FUNCTION moderation.fn_hash_match(p_sha256 text, p_phash bigint, p_max_distance integer DEFAULT 6)
  RETURNS TABLE (entry_id uuid, category text, match_type text)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, moderation AS $$
    SELECT id, category::text, 'sha256'::text FROM moderation.moderation_hash_blocklist
     WHERE sha256 = p_sha256::bpchar
    UNION ALL
    SELECT id, category::text, 'phash'::text FROM moderation.moderation_hash_blocklist
     WHERE p_phash IS NOT NULL AND phash IS NOT NULL AND bit_count((phash # p_phash)::bit(64)) <= p_max_distance
    LIMIT 1 $$"""

REFUGE_TRIGGER_FUNCTION = """CREATE FUNCTION refuges.fn_refuges_detach_legal_hold() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
  UPDATE moderation.media_reports SET refuge_id = NULL WHERE refuge_id = OLD.id AND legal_hold;
  RETURN OLD;
END $$"""

USER_TRIGGER_FUNCTION = """CREATE FUNCTION users.fn_users_detach_legal_hold() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
  UPDATE moderation.media_reports SET reporter_uid = NULL, anonymized_at = now()
   WHERE reporter_uid = OLD.uid AND legal_hold;
  UPDATE audit.audit_logs
     SET actor_uid = CASE WHEN actor_uid = OLD.uid THEN NULL ELSE actor_uid END,
         subject_uid = CASE WHEN subject_uid = OLD.uid THEN NULL ELSE subject_uid END
   WHERE legal_hold AND (actor_uid = OLD.uid OR subject_uid = OLD.uid);
  RETURN OLD;
END $$"""

FORWARD_SQL = [
    *[f'ALTER TABLE {t} ADD CONSTRAINT {_fk_name(t, c)} FOREIGN KEY ({c}) REFERENCES {rt} ({rc}) '
      f'ON DELETE {action} DEFERRABLE INITIALLY DEFERRED' for t, c, rt, rc, action in FOREIGN_KEYS],
    enable_rls_sql(REPORTS),
    enable_rls_sql(NOTICES),
    enable_rls_sql(BLOCKLIST),
    *POLICIES,
    f'GRANT SELECT, INSERT, UPDATE, DELETE ON {REPORTS} TO app',
    f'GRANT SELECT, INSERT, DELETE ON {NOTICES} TO app',
    HASH_MATCH_FUNCTION,
    'REVOKE ALL ON FUNCTION moderation.fn_hash_match(text, bigint, integer) FROM PUBLIC',
    'GRANT EXECUTE ON FUNCTION moderation.fn_hash_match(text, bigint, integer) TO app',
    REFUGE_TRIGGER_FUNCTION,
    'CREATE TRIGGER refuges_detach_legal_hold BEFORE DELETE ON refuges.refuges '
    'FOR EACH ROW EXECUTE FUNCTION refuges.fn_refuges_detach_legal_hold()',
    USER_TRIGGER_FUNCTION,
    'CREATE TRIGGER users_detach_legal_hold BEFORE DELETE ON users.users '
    'FOR EACH ROW EXECUTE FUNCTION users.fn_users_detach_legal_hold()',
]
REVERSE_SQL = [
    'DROP TRIGGER IF EXISTS users_detach_legal_hold ON users.users',
    'DROP FUNCTION IF EXISTS users.fn_users_detach_legal_hold()',
    'DROP TRIGGER IF EXISTS refuges_detach_legal_hold ON refuges.refuges',
    'DROP FUNCTION IF EXISTS refuges.fn_refuges_detach_legal_hold()',
    'DROP FUNCTION IF EXISTS moderation.fn_hash_match(text, bigint, integer)',
    f'REVOKE ALL ON {NOTICES} FROM app',
    f'REVOKE ALL ON {REPORTS} FROM app',
    *[drop_policy_sql(n, t) for n, t in POLICY_NAMES],
    disable_rls_sql(BLOCKLIST),
    disable_rls_sql(NOTICES),
    disable_rls_sql(REPORTS),
    *[f'ALTER TABLE {t} DROP CONSTRAINT {_fk_name(t, c)}' for t, c, _, _, _ in reversed(FOREIGN_KEYS)],
]


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0002_user_lists'),
        ('refuges', '0002_refuge_media_experience'),
        ('uploads', '0001_initial'),
        ('audit', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='HashBlocklistEntry',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('sha256', apps.moderation.fields.FixedCharField(blank=True, max_length=64, null=True)),
                ('phash', models.BigIntegerField(blank=True, null=True)),
                ('category', models.CharField(choices=[('csam', 'Csam'), ('other', 'Other')], db_default='csam', max_length=16)),
                ('source', models.CharField(max_length=100)),
                ('added_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
            ],
            options={
                'db_table': 'moderation"."moderation_hash_blocklist',
                'constraints': [models.CheckConstraint(condition=models.Q(('sha256__isnull', True), ('sha256__regex', '^[0-9a-f]{64}$'), _connector='OR'), name='moderation_hash_blocklist_sha256_ck'), models.CheckConstraint(condition=models.Q(('category__in', ['csam', 'other'])), name='moderation_hash_blocklist_category_ck'), models.CheckConstraint(condition=models.Q(('sha256__isnull', False), ('phash__isnull', False), _connector='OR'), name='moderation_hash_blocklist_any_ck'), models.UniqueConstraint(condition=models.Q(('sha256__isnull', False)), fields=('sha256',), name='moderation_hash_blocklist_sha256_uq')],
            },
        ),
        migrations.CreateModel(
            name='MediaReport',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('media_key', models.CharField(max_length=500)),
                ('reason', models.CharField(choices=[('child_sexual_abuse', 'Child Sexual Abuse'), ('child_endangerment', 'Child Endangerment'), ('sexual_nonconsensual', 'Sexual Nonconsensual'), ('violence_gore', 'Violence Gore'), ('terrorism_extremism', 'Terrorism Extremism'), ('hate_speech', 'Hate Speech'), ('harassment_bullying', 'Harassment Bullying'), ('animal_cruelty', 'Animal Cruelty'), ('self_harm', 'Self Harm'), ('illegal_goods', 'Illegal Goods'), ('my_image', 'My Image'), ('privacy_personal_data', 'Privacy Personal Data'), ('intellectual_property', 'Intellectual Property'), ('fraud_scam_spam', 'Fraud Scam Spam'), ('misleading_irrelevant', 'Misleading Irrelevant'), ('other', 'Other')], max_length=32)),
                ('details', models.TextField(blank=True, null=True)),
                ('status', models.CharField(choices=[('pending', 'Pending'), ('resolved', 'Resolved')], db_default='pending', max_length=8)),
                ('priority', models.CharField(choices=[('high', 'High'), ('normal', 'Normal')], db_default='normal', max_length=6)),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('resolved_at', models.DateTimeField(blank=True, null=True)),
                ('action', models.CharField(blank=True, choices=[('dismiss', 'Dismiss'), ('remove', 'Remove'), ('remove_and_strike', 'Remove And Strike')], max_length=20, null=True)),
                ('statement', models.TextField(blank=True, null=True)),
                ('source', models.CharField(choices=[('user', 'User'), ('automatic', 'Automatic')], db_default='user', max_length=9)),
                ('legal_hold', models.BooleanField(db_default=False)),
                ('anonymized_at', models.DateTimeField(blank=True, null=True)),
                ('media_creator', models.ForeignKey(blank=True, db_column='media_creator_uid', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('refuge', models.ForeignKey(blank=True, db_column='refuge_id', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
                ('reporter', models.ForeignKey(blank=True, db_column='reporter_uid', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('resolved_by', models.ForeignKey(blank=True, db_column='resolved_by', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'moderation"."media_reports',
            },
        ),
        migrations.CreateModel(
            name='ModerationNotice',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('type', models.CharField(choices=[('content_hidden', 'Content Hidden'), ('content_restored', 'Content Restored'), ('content_removed', 'Content Removed'), ('strike', 'Strike'), ('account_blocked', 'Account Blocked'), ('upload_blocked', 'Upload Blocked')], max_length=20)),
                ('statement', models.TextField()),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('media_key', models.CharField(blank=True, max_length=500, null=True)),
                ('reason', models.CharField(blank=True, choices=[('child_sexual_abuse', 'Child Sexual Abuse'), ('child_endangerment', 'Child Endangerment'), ('sexual_nonconsensual', 'Sexual Nonconsensual'), ('violence_gore', 'Violence Gore'), ('terrorism_extremism', 'Terrorism Extremism'), ('hate_speech', 'Hate Speech'), ('harassment_bullying', 'Harassment Bullying'), ('animal_cruelty', 'Animal Cruelty'), ('self_harm', 'Self Harm'), ('illegal_goods', 'Illegal Goods'), ('my_image', 'My Image'), ('privacy_personal_data', 'Privacy Personal Data'), ('intellectual_property', 'Intellectual Property'), ('fraud_scam_spam', 'Fraud Scam Spam'), ('misleading_irrelevant', 'Misleading Irrelevant'), ('other', 'Other')], max_length=32, null=True)),
                ('action', models.CharField(blank=True, choices=[('dismiss', 'Dismiss'), ('remove', 'Remove'), ('remove_and_strike', 'Remove And Strike'), ('auto_hide', 'Auto Hide'), ('upload_blocked', 'Upload Blocked')], max_length=20, null=True)),
                ('automated', models.BooleanField(db_default=False)),
                ('strikes', models.SmallIntegerField(blank=True, null=True)),
                ('refuge', models.ForeignKey(blank=True, db_column='refuge_id', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
                ('report', models.ForeignKey(blank=True, db_column='report_id', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='moderation.mediareport')),
                ('user', models.ForeignKey(db_column='user_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
            ],
            options={
                'db_table': 'moderation"."moderation_notices',
            },
        ),
        migrations.AddIndex(
            model_name='mediareport',
            index=models.Index(fields=['status', 'priority', 'created_at', 'id'], name='media_reports_list_idx'),
        ),
        migrations.AddIndex(
            model_name='mediareport',
            index=models.Index(fields=['reporter'], name='media_reports_reporter_idx'),
        ),
        migrations.AddIndex(
            model_name='mediareport',
            index=models.Index(condition=models.Q(('media_creator__isnull', False)), fields=['media_creator'], name='media_reports_creator_idx'),
        ),
        migrations.AddIndex(
            model_name='mediareport',
            index=models.Index(condition=models.Q(('resolved_by__isnull', False)), fields=['resolved_by'], name='media_reports_resolver_idx'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('reason__in', ['child_sexual_abuse', 'child_endangerment', 'sexual_nonconsensual', 'violence_gore', 'terrorism_extremism', 'hate_speech', 'harassment_bullying', 'animal_cruelty', 'self_harm', 'illegal_goods', 'my_image', 'privacy_personal_data', 'intellectual_property', 'fraud_scam_spam', 'misleading_irrelevant', 'other'])), name='media_reports_reason_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ['pending', 'resolved'])), name='media_reports_status_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('priority__in', ['high', 'normal'])), name='media_reports_priority_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('action__isnull', True), ('action__in', ['dismiss', 'remove', 'remove_and_strike']), _connector='OR'), name='media_reports_action_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('source__in', ['user', 'automatic'])), name='media_reports_source_values_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('reason', 'other'), _negated=True), models.Q(('details__isnull', False), django.db.models.expressions.NegatedExpression(django.db.models.lookups.Exact(models.Func(models.F('details'), models.Value(' \t\n\r\x0c\x0b'), function='btrim', output_field=models.TextField()), models.Value('')))), _connector='OR'), name='media_reports_other_details_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('details__isnull', True), django.db.models.lookups.LessThanOrEqual(models.Func(models.F('details'), function='char_length', output_field=models.IntegerField()), models.Value(1000)), _connector='OR'), name='media_reports_details_len_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('statement__isnull', True), django.db.models.lookups.LessThanOrEqual(models.Func(models.F('statement'), function='char_length', output_field=models.IntegerField()), models.Value(2000)), _connector='OR'), name='media_reports_statement_len_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('source', 'user'), models.Q(('reporter__isnull', False), ('anonymized_at__isnull', False), _connector='OR')), models.Q(('source', 'automatic'), ('reporter__isnull', True)), _connector='OR'), name='media_reports_source_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('anonymized_at__isnull', True), ('legal_hold', True), _connector='OR'), name='media_reports_hold_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('status', 'pending'), ('resolved_at__isnull', True), ('resolved_by__isnull', True), ('action__isnull', True), ('statement__isnull', True)), models.Q(('status', 'resolved'), ('resolved_at__isnull', False), ('action__isnull', False), ('statement__isnull', False)), _connector='OR'), name='media_reports_resolution_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(('reporter__isnull', True), ('media_creator__isnull', True), models.Q(('reporter', models.F('media_creator')), _negated=True), _connector='OR'), name='media_reports_not_own_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.UniqueConstraint(condition=models.Q(('reporter__isnull', False)), fields=('refuge', 'media_key', 'reporter'), name='media_reports_unique_reporter_uq'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.UniqueConstraint(condition=models.Q(('source', 'automatic')), fields=('refuge', 'media_key'), name='media_reports_unique_auto_uq', nulls_distinct=False),
        ),
        migrations.AddIndex(
            model_name='moderationnotice',
            index=models.Index(fields=['user', '-created_at', '-id'], name='moderation_notices_user_idx'),
        ),
        migrations.AddIndex(
            model_name='moderationnotice',
            index=models.Index(condition=models.Q(('report__isnull', False)), fields=['report'], name='moderation_notices_report_idx'),
        ),
        migrations.AddIndex(
            model_name='moderationnotice',
            index=models.Index(condition=models.Q(('refuge__isnull', False)), fields=['refuge'], name='moderation_notices_refuge_idx'),
        ),
        migrations.AddConstraint(
            model_name='moderationnotice',
            constraint=models.CheckConstraint(condition=models.Q(('type__in', ['content_hidden', 'content_restored', 'content_removed', 'strike', 'account_blocked', 'upload_blocked'])), name='moderation_notices_type_ck'),
        ),
        migrations.AddConstraint(
            model_name='moderationnotice',
            constraint=models.CheckConstraint(condition=models.Q(('action__isnull', True), ('action__in', ['dismiss', 'remove', 'remove_and_strike', 'auto_hide', 'upload_blocked']), _connector='OR'), name='moderation_notices_action_ck'),
        ),
        migrations.AddConstraint(
            model_name='moderationnotice',
            constraint=models.CheckConstraint(condition=models.Q(('reason__isnull', True), ('reason__in', ['child_sexual_abuse', 'child_endangerment', 'sexual_nonconsensual', 'violence_gore', 'terrorism_extremism', 'hate_speech', 'harassment_bullying', 'animal_cruelty', 'self_harm', 'illegal_goods', 'my_image', 'privacy_personal_data', 'intellectual_property', 'fraud_scam_spam', 'misleading_irrelevant', 'other']), _connector='OR'), name='moderation_notices_reason_ck'),
        ),
        migrations.AddConstraint(
            model_name='moderationnotice',
            constraint=models.CheckConstraint(condition=models.Q(('strikes__isnull', True), django.db.models.lookups.GreaterThanOrEqual(models.F('strikes'), models.Value(0)), _connector='OR'), name='moderation_notices_strikes_ck'),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
