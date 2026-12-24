"""
Una sola taula de visites (docs/design/postgres-schema.md §2.10): `activity.visit_participants`, amb PK
`(refuge_id, visit_date, user_uid)`, substitueix `refuge_visits` + `refuge_visit_participants`. La visita sense ningú
deixa de poder existir i, amb ella, sobren el trigger, les dues funcions i el bloqueig assessor de la 0002.

Les taules les creen i les esborren les operacions de Django (`DROP TABLE` s'emporta índexs, FK, RLS i grants); el SQL
només mou les files i posa el que Django no sap fer. Les files passen per `ROWS`, una taula que neix i mor dins la
transacció de la migració, i s'insereixen **abans** de crear les FK diferides: amb files pendents de comprovar,
Postgres no deixa fer `CREATE INDEX` («pending trigger events»). La reversa torna a crear les dues taules, amb una
visita per cada `(refugi, data)`, i hi reaplica el SQL de la 0001 i la 0002.
"""
from importlib import import_module

import django.db.models.deletion
from django.db import migrations, models

import apps.core.db_functions
from apps.core.migration_utils import PostgresRunSQL, enable_rls_sql
from apps.core.rls import create_policy_sql, expand_macros

initial = import_module('apps.visits.migrations.0001_initial')
empty_visits = import_module('apps.visits.migrations.0002_drop_empty_visits_trigger')

ROWS = 'activity.visits_0003_rows'
PARTS = 'activity.visit_participants'
TOTALS = 'activity.refuge_visit_totals'
COLUMNS = 'refuge_id, visit_date, user_uid, num_visitors, created_at'


def lock_sql(*tables):
    """
    Cap fila nova es pot colar després de la còpia. Usuaris i refugis també: esborrar o crear una FK els bloqueja
    igualment, i agafar-ho tot al principi i en l'ordre de les peticions evita un deadlock amb les que ja han començat.
    """
    return f"LOCK TABLE users.users, refuges.refuges, {', '.join(tables)} IN ACCESS EXCLUSIVE MODE"


SAVE_OLD_ROWS = [
    lock_sql(initial.VISITS, initial.PARTS),
    *empty_visits.REVERSE_SQL,
    f'CREATE TABLE {ROWS} AS SELECT v.refuge_id, v.visit_date, p.user_uid, p.num_visitors, p.created_at '
    f'FROM {initial.PARTS} p JOIN {initial.VISITS} v ON v.id = p.visit_id',
    f'DROP VIEW {TOTALS}',
]
RESTORE_OLD_ROWS = [
    f'INSERT INTO {initial.VISITS} (refuge_id, visit_date, created_at) '
    f'SELECT refuge_id, visit_date, min(created_at) FROM {ROWS} GROUP BY refuge_id, visit_date',
    f'INSERT INTO {initial.PARTS} (visit_id, user_uid, num_visitors, created_at) '
    f'SELECT v.id, r.user_uid, r.num_visitors, r.created_at '
    f'FROM {ROWS} r JOIN {initial.VISITS} v USING (refuge_id, visit_date)',
    f'DROP TABLE {ROWS}',
    *initial.FORWARD_SQL,
    *empty_visits.FORWARD_SQL,
]

FILL_NEW_TABLE = [
    f'INSERT INTO {PARTS} ({COLUMNS}) SELECT {COLUMNS} FROM {ROWS}',
    f'DROP TABLE {ROWS}',
    f'ALTER TABLE {PARTS} ADD CONSTRAINT visit_participants_refuge_id_fk FOREIGN KEY (refuge_id) '
    f'REFERENCES refuges.refuges (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    f'ALTER TABLE {PARTS} ADD CONSTRAINT visit_participants_user_uid_fk FOREIGN KEY (user_uid) '
    f'REFERENCES users.users (uid) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    # Privada: cada usuari només veu i escriu la seva fila; l'admin només llegeix.
    enable_rls_sql(PARTS),
    create_policy_sql('vparts_select', PARTS, 'SELECT', using='user_uid = {U} OR {ADM} OR {SYS}'),
    create_policy_sql('vparts_insert', PARTS, 'INSERT', with_check='user_uid = {U} OR {SYS}'),
    create_policy_sql('vparts_update', PARTS, 'UPDATE', using='user_uid = {U} OR {SYS}',
                      with_check='user_uid = {U} OR {SYS}'),
    create_policy_sql('vparts_delete', PARTS, 'DELETE', using='user_uid = {U} OR {SYS}'),
    f'GRANT SELECT, INSERT, UPDATE (num_visitors), DELETE ON {PARTS} TO app',
    # Total sense exposar qui hi va: la vista s'executa com a propietari (sense `security_invoker`) i salta la RLS. El
    # `WHERE` és la condició de l'antiga política `visits_select`: sense usuari no es veu ni que hi ha una visita.
    f'CREATE VIEW {TOTALS} AS SELECT refuge_id, visit_date, sum(num_visitors)::integer AS total_visitors FROM {PARTS} '
    f"WHERE {expand_macros('{U} IS NOT NULL OR {SYS}')} GROUP BY refuge_id, visit_date",
    f'GRANT SELECT ON {TOTALS} TO app',
]
SAVE_NEW_ROWS = [
    lock_sql(PARTS),
    f'CREATE TABLE {ROWS} AS SELECT {COLUMNS} FROM {PARTS}',
    f'DROP VIEW {TOTALS}',
]


class Migration(migrations.Migration):

    dependencies = [
        ('visits', '0002_drop_empty_visits_trigger'),
    ]

    operations = [
        PostgresRunSQL(sql=SAVE_OLD_ROWS, reverse_sql=RESTORE_OLD_ROWS),
        migrations.DeleteModel(name='VisitTotal'),
        migrations.DeleteModel(name='VisitParticipant'),
        migrations.DeleteModel(name='RefugeVisit'),
        migrations.CreateModel(
            name='VisitParticipant',
            fields=[
                ('pk', models.CompositePrimaryKey(
                    'refuge', 'visit_date', 'user', blank=True, editable=False, primary_key=True, serialize=False)),
                ('refuge', models.ForeignKey(
                    db_column='refuge_id', db_constraint=False, db_index=False,
                    on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refuge')),
                ('visit_date', models.DateField()),
                ('user', models.ForeignKey(
                    db_column='user_uid', db_constraint=False, db_index=False,
                    on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('num_visitors', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=apps.core.db_functions.TransactionNow())),
            ],
            options={
                'db_table': 'activity"."visit_participants',
                # Aquí i no amb `AddIndex`: la seva reversa fa `DROP INDEX` sense schema (GOTCHAS #94).
                'indexes': [
                    models.Index(fields=['user'], include=('refuge', 'visit_date', 'num_visitors'),
                                 name='visit_participants_user_idx'),
                    models.Index(fields=['visit_date'], name='visit_participants_date_idx'),
                ],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(('num_visitors__gte', 1)),
                                           name='visit_participants_num_visitors_ck'),
                ],
            },
        ),
        migrations.CreateModel(
            name='VisitTotal',
            fields=[
                ('pk', models.CompositePrimaryKey(
                    'refuge', 'visit_date', blank=True, editable=False, primary_key=True, serialize=False)),
                ('refuge', models.ForeignKey(
                    db_column='refuge_id', db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING,
                    related_name='+', to='refuges.refuge')),
                ('visit_date', models.DateField()),
                ('total_visitors', models.IntegerField()),
            ],
            options={
                'db_table': 'activity"."refuge_visit_totals',
                'managed': False,
            },
        ),
        PostgresRunSQL(sql=FILL_NEW_TABLE, reverse_sql=SAVE_NEW_ROWS),
    ]
