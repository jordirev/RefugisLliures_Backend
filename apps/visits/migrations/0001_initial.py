import apps.core.db_functions
import django.db.models.deletion
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql
from apps.core.rls import create_policy_sql

VISITS = 'activity.refuge_visits'
PARTS = 'activity.refuge_visit_participants'
TOTALS = 'activity.refuge_visit_totals'

FORWARD_SQL = [
    f'ALTER TABLE {PARTS} RENAME CONSTRAINT refuge_visit_participants_pkey TO participants_pk',
    f'ALTER TABLE {VISITS} ADD CONSTRAINT refuge_visits_refuge_id_fk FOREIGN KEY (refuge_id) '
    f'REFERENCES refuges.refuges (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    f'ALTER TABLE {PARTS} ADD CONSTRAINT refuge_visit_participants_visit_id_fk FOREIGN KEY (visit_id) '
    f'REFERENCES {VISITS} (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    f'ALTER TABLE {PARTS} ADD CONSTRAINT refuge_visit_participants_user_uid_fk FOREIGN KEY (user_uid) '
    f'REFERENCES users.users (uid) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    enable_rls_sql(VISITS),
    create_policy_sql('visits_select', VISITS, 'SELECT', using='{U} IS NOT NULL OR {SYS}'),
    create_policy_sql('visits_insert', VISITS, 'INSERT', with_check='{U} IS NOT NULL OR {SYS}'),
    create_policy_sql('visits_delete', VISITS, 'DELETE', using='{SYS}'),
    f'GRANT SELECT, INSERT, DELETE ON {VISITS} TO app',
    enable_rls_sql(PARTS),
    create_policy_sql('vparts_select', PARTS, 'SELECT', using='user_uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql('vparts_insert', PARTS, 'INSERT', with_check='user_uid = {U} OR {SYS}'),
    create_policy_sql('vparts_update', PARTS, 'UPDATE', using='user_uid = {U} OR {SYS}',
                      with_check='user_uid = {U} OR {SYS}'),
    create_policy_sql('vparts_delete', PARTS, 'DELETE', using='user_uid = {U} OR {SYS}'),
    f'GRANT SELECT, INSERT, UPDATE, DELETE ON {PARTS} TO app',
    # Totals sense exposar qui hi va: la vista s'executa amb els privilegis del propietari (sense `security_invoker`),
    # per tant suma totes les files encara que la RLS només deixi veure la de l'usuari (§4.1).
    f'CREATE VIEW {TOTALS} AS SELECT p.visit_id, sum(p.num_visitors)::integer AS total_visitors '
    f'FROM {PARTS} p GROUP BY p.visit_id',
    f'GRANT SELECT ON {TOTALS} TO app',
]

REVERSE_SQL = [
    f'REVOKE ALL ON {TOTALS} FROM app',
    f'DROP VIEW {TOTALS}',
    f'REVOKE ALL ON {PARTS} FROM app',
    drop_policy_sql('vparts_delete', PARTS),
    drop_policy_sql('vparts_update', PARTS),
    drop_policy_sql('vparts_insert', PARTS),
    drop_policy_sql('vparts_select', PARTS),
    disable_rls_sql(PARTS),
    f'REVOKE ALL ON {VISITS} FROM app',
    drop_policy_sql('visits_delete', VISITS),
    drop_policy_sql('visits_insert', VISITS),
    drop_policy_sql('visits_select', VISITS),
    disable_rls_sql(VISITS),
    f'ALTER TABLE {PARTS} DROP CONSTRAINT refuge_visit_participants_user_uid_fk',
    f'ALTER TABLE {PARTS} DROP CONSTRAINT refuge_visit_participants_visit_id_fk',
    f'ALTER TABLE {VISITS} DROP CONSTRAINT refuge_visits_refuge_id_fk',
    f'ALTER TABLE {PARTS} RENAME CONSTRAINT participants_pk TO refuge_visit_participants_pkey',
]

class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0001_initial'),
        ('refuges', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='RefugeVisit',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('visit_date', models.DateField()),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('refuge', models.ForeignKey(db_column='refuge_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
            ],
            options={
                'db_table': 'activity"."refuge_visits',
            },
        ),
        migrations.CreateModel(
            name='VisitTotal',
            fields=[
                ('visit', models.OneToOneField(db_column='visit_id', db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, primary_key=True, related_name='totals', serialize=False, to='visits.refugevisit')),
                ('total_visitors', models.IntegerField()),
            ],
            options={
                'db_table': 'activity"."refuge_visit_totals',
                'managed': False,
            },
        ),
        migrations.CreateModel(
            name='VisitParticipant',
            fields=[
                ('pk', models.CompositePrimaryKey('visit', 'user', blank=True, editable=False, primary_key=True, serialize=False)),
                ('num_visitors', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
                ('user', models.ForeignKey(db_column='user_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('visit', models.ForeignKey(db_column='visit_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='visits.refugevisit')),
            ],
            options={
                'db_table': 'activity"."refuge_visit_participants',
            },
        ),
        migrations.AddIndex(
            model_name='refugevisit',
            index=models.Index(fields=['visit_date'], name='visits_date_idx'),
        ),
        migrations.AddConstraint(
            model_name='refugevisit',
            constraint=models.UniqueConstraint(fields=('refuge', 'visit_date'), name='visits_refuge_date_uq'),
        ),
        migrations.AddIndex(
            model_name='visitparticipant',
            index=models.Index(fields=['user'], include=('visit', 'num_visitors'), name='participants_user_idx'),
        ),
        migrations.AddConstraint(
            model_name='visitparticipant',
            constraint=models.CheckConstraint(condition=models.Q(('num_visitors__gte', 1)), name='participants_num_visitors_ck'),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
