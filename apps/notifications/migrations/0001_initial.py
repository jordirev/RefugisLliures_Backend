import apps.core.db_functions
import django.db.models.deletion
from django.db import migrations, models

from apps.core.migration_utils import (
    DropDjangoLikeIndexes, PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql)
from apps.core.rls import create_policy_sql

DEVICES = 'users.push_devices'
MUTES = 'users.notification_mutes'
TABLES = (DEVICES, MUTES)

POLICIES = [
    ('push_devices_select', DEVICES, 'SELECT', {'using': '{SYS}'}),
    ('push_devices_insert', DEVICES, 'INSERT', {'with_check': '{SYS}'}),
    ('push_devices_update', DEVICES, 'UPDATE', {'using': '{SYS}', 'with_check': '{SYS}'}),
    ('push_devices_delete', DEVICES, 'DELETE', {'using': '{SYS}'}),
    ('notification_mutes_select', MUTES, 'SELECT', {'using': 'user_uid = {U} OR {SYS}'}),
    ('notification_mutes_insert', MUTES, 'INSERT', {'with_check': 'user_uid = {U}'}),
    ('notification_mutes_delete', MUTES, 'DELETE', {'using': 'user_uid = {U}'}),
]


def _pk(table):
    return f"{table.split('.')[1]}_pk"


def _fk(table):
    return f"{table.split('.')[1]}_user_uid_fk"


FORWARD_SQL = [
    *[f'ALTER TABLE {t} RENAME CONSTRAINT {_pk(t)}ey TO {_pk(t)}' for t in TABLES],
    *[f'ALTER TABLE {t} ADD CONSTRAINT {_fk(t)} FOREIGN KEY (user_uid) REFERENCES users.users (uid) ON DELETE CASCADE'
      for t in TABLES],
    *[enable_rls_sql(t) for t in TABLES],
    *[create_policy_sql(name, table, cmd, **rules) for name, table, cmd, rules in POLICIES],
    f'GRANT SELECT, INSERT, UPDATE, DELETE ON {DEVICES} TO app',
    f'GRANT SELECT, INSERT, DELETE ON {MUTES} TO app',
]
REVERSE_SQL = [
    *[f'REVOKE ALL ON {t} FROM app' for t in TABLES],
    *[drop_policy_sql(name, table) for name, table, _, _ in POLICIES],
    *[disable_rls_sql(t) for t in TABLES],
    *[f'ALTER TABLE {t} DROP CONSTRAINT {_fk(t)}' for t in TABLES],
    *[f'ALTER TABLE {t} RENAME CONSTRAINT {_pk(t)} TO {_pk(t)}ey' for t in TABLES],
]


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("accounts", "0005_galician_aranese_portuguese"),
    ]

    operations = [
        migrations.CreateModel(
            name="NotificationMute",
            fields=[
                (
                    "pk",
                    models.CompositePrimaryKey(
                        "user",
                        "kind",
                        blank=True,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("renovation_changes", "Renovation Changes"),
                            ("renovation_on_visit", "Renovation On Visit"),
                            ("renovation_joined", "Renovation Joined"),
                            ("doubt_answers", "Doubt Answers"),
                            ("proposals", "Proposals"),
                            ("moderation", "Moderation"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        db_column="user_uid",
                        db_constraint=False,
                        db_index=False,
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="+",
                        to="accounts.useraccount",
                    ),
                ),
            ],
            options={
                "db_table": 'users"."notification_mutes',
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "kind__in",
                                [
                                    "renovation_changes",
                                    "renovation_on_visit",
                                    "renovation_joined",
                                    "doubt_answers",
                                    "proposals",
                                    "moderation",
                                ],
                            )
                        ),
                        name="notification_mutes_kind_ck",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="PushDevice",
            fields=[
                ("token", models.TextField(primary_key=True, serialize=False)),
                (
                    "seen_at",
                    models.DateTimeField(
                        db_default=apps.core.db_functions.TransactionNow()
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        db_column="user_uid",
                        db_constraint=False,
                        db_index=False,
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="+",
                        to="accounts.useraccount",
                    ),
                ),
            ],
            options={
                "db_table": 'users"."push_devices',
                "indexes": [
                    models.Index(
                        fields=["user", "-seen_at"], name="push_devices_user_idx"
                    )
                ],
            },
        ),
        DropDjangoLikeIndexes([
            ('users', 'push_devices_token_39c26777_like', 'push_devices', 'token', 'text_pattern_ops'),
        ]),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
