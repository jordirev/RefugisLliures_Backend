from django.db import migrations

from apps.core.migration_utils import PostgresRunSQL

# La mateixa funció de `0001_initial` (§2.9) amb dos canvis; `CREATE OR REPLACE` en conserva el `REVOKE` i els triggers:
# - `FOR NO KEY UPDATE`: continua serialitzant els vots, però no espera el `KEY SHARE` que una altra transacció té sobre
#   el refugi per una FK (p. ex. una confirmació de diverses fotos), que acabava en `lock_timeout` i un 500.
# - `condition_counted_at` no pot quedar abans del reinici que la fila bloquejada ja porta (la transacció del vot pot haver
#   començat abans que la de l'aprovació): si no, el proper canvi de valor es comptaria com un segon vot.
FN_CONDITION = """
CREATE OR REPLACE FUNCTION activity.fn_experience_condition() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, refuges AS $$
DECLARE r refuges.refuges%ROWTYPE; new_vote boolean := false;
BEGIN
  SELECT * INTO r FROM refuges.refuges WHERE id = NEW.refuge_id {lock};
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
    NEW.condition_counted_at := {counted_at};
  ELSE
    UPDATE refuges.refuges
       SET condition = LEAST(3, GREATEST(0, condition
                       + (NEW.condition - OLD.condition)::double precision / num_contributed_conditions))
     WHERE id = NEW.refuge_id;              -- n no canvia
  END IF;
  RETURN NEW;
END $$"""


class Migration(migrations.Migration):

    dependencies = [
        ('experiences', '0001_initial'),
    ]

    operations = [
        PostgresRunSQL(
            sql=FN_CONDITION.format(lock='FOR NO KEY UPDATE', counted_at='GREATEST(now(), r.condition_reset_at)'),
            reverse_sql=FN_CONDITION.format(lock='FOR UPDATE', counted_at='now()'),
        ),
    ]
