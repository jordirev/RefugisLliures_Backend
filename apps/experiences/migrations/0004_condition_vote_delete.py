from importlib import import_module

from django.db import migrations

from apps.core.migration_utils import PostgresRunSQL

# Esborrar una experiència (també en cascada, amb el compte del creador) en retira el vot (decisió del PO, 25/12/2026).
# Respecte de `0002_condition_trigger_lock`:
# - el primer vot (`n = 0`) desa a `condition_seed` la condició que substitueix, i en retirar l'últim vot es recupera;
# - branca `DELETE`: no fa res si el refugi també s'esborra, si el vot és anterior a l'últim reinici (ja no compta) o si
#   només queda el valor d'una proposta aprovada, que no és cap vot d'experiència;
# - l'arrodoniment evita que un error de coma flotant (1,4999… en lloc d'1,5) canviï l'enter que veu el client.
# `CREATE OR REPLACE` conserva el `REVOKE` i els altres dos triggers.
FN_CONDITION = """
CREATE OR REPLACE FUNCTION activity.fn_experience_condition() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, refuges AS $$
DECLARE r refuges.refuges%ROWTYPE; new_vote boolean := false;
BEGIN
  IF TG_OP = 'DELETE' THEN
    SELECT * INTO r FROM refuges.refuges WHERE id = OLD.refuge_id FOR NO KEY UPDATE;
    IF NOT FOUND OR r.num_contributed_conditions = 0
       OR (r.condition_reset_at IS NOT NULL
           AND (OLD.condition_counted_at < r.condition_reset_at OR r.num_contributed_conditions = 1)) THEN
      RETURN NULL;
    END IF;
    IF r.num_contributed_conditions = 1 THEN
      UPDATE refuges.refuges
         SET condition = condition_seed, condition_seed = NULL, num_contributed_conditions = 0
       WHERE id = OLD.refuge_id;
    ELSE
      UPDATE refuges.refuges
         SET condition = LEAST(3, GREATEST(0, round(((condition * num_contributed_conditions - OLD.condition)
                         / (num_contributed_conditions - 1))::numeric, 9)))::double precision,
             num_contributed_conditions = num_contributed_conditions - 1
       WHERE id = OLD.refuge_id;
    END IF;
    RETURN NULL;                              -- trigger AFTER: el valor retornat s'ignora
  END IF;

  SELECT * INTO r FROM refuges.refuges WHERE id = NEW.refuge_id FOR NO KEY UPDATE;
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
           condition_seed = CASE WHEN num_contributed_conditions = 0 THEN condition ELSE condition_seed END,
           num_contributed_conditions = num_contributed_conditions + 1
     WHERE id = NEW.refuge_id;
    NEW.condition_counted_at := GREATEST(now(), r.condition_reset_at);
  ELSE
    UPDATE refuges.refuges
       SET condition = LEAST(3, GREATEST(0, condition
                       + (NEW.condition - OLD.condition)::double precision / num_contributed_conditions))
     WHERE id = NEW.refuge_id;              -- n no canvia
  END IF;
  RETURN NEW;
END $$"""

PREVIOUS_FN_CONDITION = import_module('apps.experiences.migrations.0002_condition_trigger_lock').FN_CONDITION.format(
    lock='FOR NO KEY UPDATE', counted_at='GREATEST(now(), r.condition_reset_at)')


class Migration(migrations.Migration):

    dependencies = [
        ('experiences', '0003_visited_on'),
        ('refuges', '0008_condition_seed'),
    ]

    operations = [
        PostgresRunSQL(
            sql=[
                FN_CONDITION,
                'CREATE TRIGGER experiences_condition_del AFTER DELETE ON activity.experiences '
                'FOR EACH ROW EXECUTE FUNCTION activity.fn_experience_condition()',
            ],
            reverse_sql=[
                'DROP TRIGGER experiences_condition_del ON activity.experiences',
                PREVIOUS_FN_CONDITION,
            ],
        ),
    ]
