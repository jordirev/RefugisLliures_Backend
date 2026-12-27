from django.db import migrations

from apps.core.migration_utils import PostgresRunSQL

FN_LOCK = """CREATE FUNCTION activity.fn_visit_lock(p_refuge uuid, p_date date) RETURNS void
  LANGUAGE sql SET search_path = pg_catalog AS $$
  SELECT pg_advisory_xact_lock(hashtextextended('visit:' || p_refuge::text || ':' || to_char(p_date, 'YYYY-MM-DD'), 0)) $$"""

FN_DROP_EMPTY = """CREATE FUNCTION activity.fn_visit_drop_if_empty() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, activity AS $$
DECLARE v record;
BEGIN
  FOR v IN
    SELECT id, refuge_id, visit_date FROM activity.refuge_visits
     WHERE id IN (SELECT visit_id FROM old_rows)
     ORDER BY refuge_id, visit_date
  LOOP
    PERFORM activity.fn_visit_lock(v.refuge_id, v.visit_date);
    -- sentència nova després del bloqueig: veu els participants que acaben de comprometre els qui s'apuntaven
    DELETE FROM activity.refuge_visits r
     WHERE r.id = v.id
       AND NOT EXISTS (SELECT 1 FROM activity.refuge_visit_participants p WHERE p.visit_id = v.id);
  END LOOP;
  RETURN NULL;
END $$"""

FORWARD_SQL = [
    FN_LOCK,
    'REVOKE ALL ON FUNCTION activity.fn_visit_lock(uuid, date) FROM PUBLIC',
    'GRANT EXECUTE ON FUNCTION activity.fn_visit_lock(uuid, date) TO app',
    FN_DROP_EMPTY,
    'REVOKE ALL ON FUNCTION activity.fn_visit_drop_if_empty() FROM PUBLIC',
    'CREATE TRIGGER participants_drop_empty_visit AFTER DELETE ON activity.refuge_visit_participants '
    'REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT EXECUTE FUNCTION activity.fn_visit_drop_if_empty()',
    'DELETE FROM activity.refuge_visits v WHERE NOT EXISTS '
    '(SELECT 1 FROM activity.refuge_visit_participants p WHERE p.visit_id = v.id)',
]

REVERSE_SQL = [
    'DROP TRIGGER participants_drop_empty_visit ON activity.refuge_visit_participants',
    'DROP FUNCTION activity.fn_visit_drop_if_empty()',
    'DROP FUNCTION activity.fn_visit_lock(uuid, date)',
]


class Migration(migrations.Migration):

    dependencies = [
        ('visits', '0001_initial'),
    ]

    operations = [
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
