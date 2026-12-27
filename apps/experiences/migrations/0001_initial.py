import apps.core.db_functions
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.lookups
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql
from apps.core.rls import create_policy_sql

EXP = 'activity.experiences'

FOREIGN_KEYS = [
    ('refuge_id', 'refuges.refuges', 'id'),
    ('creator_uid', 'users.users', 'uid'),
]

FN_CONDITION = """
CREATE FUNCTION activity.fn_experience_condition() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, refuges AS $$
DECLARE r refuges.refuges%ROWTYPE; new_vote boolean := false;
BEGIN
  SELECT * INTO r FROM refuges.refuges WHERE id = NEW.refuge_id FOR UPDATE;
  IF TG_OP = 'INSERT' THEN
    new_vote := true;
  ELSIF r.num_contributed_conditions = 0
     OR (r.condition_reset_at IS NOT NULL AND OLD.condition_counted_at < r.condition_reset_at) THEN
    new_vote := true;                       -- valor antic (abans del reset) o cap vot comptat
  END IF;
  IF new_vote THEN
    UPDATE refuges.refuges
       SET condition = (COALESCE(condition, 0) * num_contributed_conditions + NEW.condition)
                       / (num_contributed_conditions + 1),
           num_contributed_conditions = num_contributed_conditions + 1
     WHERE id = NEW.refuge_id;
    NEW.condition_counted_at := now();
  ELSE
    UPDATE refuges.refuges
       SET condition = LEAST(3, GREATEST(0, condition
                       + (NEW.condition - OLD.condition)::double precision / num_contributed_conditions))
     WHERE id = NEW.refuge_id;              -- n no canvia
  END IF;
  RETURN NEW;
END $$"""


def _fk_name(column):
    return f'experiences_{column}_fk'


POLICIES = [
    create_policy_sql('exp_select', EXP, 'SELECT', using='true'),
    create_policy_sql('exp_insert', EXP, 'INSERT', with_check='creator_uid = {U} OR {SYS}'),
    create_policy_sql('exp_update', EXP, 'UPDATE', using='creator_uid = {U} OR {ADM} OR {SYS}',
                      with_check='creator_uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql('exp_delete', EXP, 'DELETE', using='creator_uid = {U} OR {ADM} OR {SYS}'),
]

FORWARD_SQL = [
    *[f'ALTER TABLE {EXP} ADD CONSTRAINT {_fk_name(c)} FOREIGN KEY ({c}) REFERENCES {rt} ({rc}) '
      f'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED' for c, rt, rc in FOREIGN_KEYS],
    FN_CONDITION,
    'REVOKE ALL ON FUNCTION activity.fn_experience_condition() FROM PUBLIC',
    f'CREATE TRIGGER experiences_condition_ins BEFORE INSERT ON {EXP} '
    f'FOR EACH ROW EXECUTE FUNCTION activity.fn_experience_condition()',
    f'CREATE TRIGGER experiences_condition_upd BEFORE UPDATE OF condition ON {EXP} '
    f'FOR EACH ROW WHEN (OLD.condition IS DISTINCT FROM NEW.condition) '
    f'EXECUTE FUNCTION activity.fn_experience_condition()',
    enable_rls_sql(EXP),
    *POLICIES,
    f'GRANT SELECT, INSERT, UPDATE, DELETE ON {EXP} TO app',
]
REVERSE_SQL = [
    f'REVOKE ALL ON {EXP} FROM app',
    *[drop_policy_sql(n, EXP) for n in ('exp_delete', 'exp_update', 'exp_insert', 'exp_select')],
    disable_rls_sql(EXP),
    f'DROP TRIGGER experiences_condition_upd ON {EXP}',
    f'DROP TRIGGER experiences_condition_ins ON {EXP}',
    'DROP FUNCTION activity.fn_experience_condition()',
    *[f'ALTER TABLE {EXP} DROP CONSTRAINT {_fk_name(c)}' for c, _, _ in reversed(FOREIGN_KEYS)],
]


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0002_user_lists'),
        ('refuges', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='Experience',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('comment', models.TextField()),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('modified_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('condition', models.SmallIntegerField()),
                ('condition_counted_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('creator', models.ForeignKey(db_column='creator_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('refuge', models.ForeignKey(db_column='refuge_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
            ],
            options={
                'db_table': 'activity"."experiences',
                'indexes': [models.Index(fields=['refuge', '-modified_at', '-id'], name='experiences_refuge_idx'), models.Index(fields=['creator', '-modified_at'], name='experiences_creator_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(django.db.models.expressions.NegatedExpression(django.db.models.lookups.Exact(models.Func(models.F('comment'), models.Value(' \t\n\r\x0c\x0b'), function='btrim', output_field=models.TextField()), models.Value(''))), django.db.models.lookups.LessThanOrEqual(models.Func(models.F('comment'), function='char_length', output_field=models.IntegerField()), models.Value(2000))), name='experiences_comment_ck'), models.CheckConstraint(condition=models.Q(('condition__gte', 0), ('condition__lte', 3)), name='experiences_condition_ck')],
            },
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
