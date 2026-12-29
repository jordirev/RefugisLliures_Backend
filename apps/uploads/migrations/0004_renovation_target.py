import django.db.models.deletion
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, drop_policy_sql
from apps.core.rls import create_policy_sql

TABLE = 'moderation.upload_intents'
FK_NAME = 'upload_intents_renovation_id_fk'
OWN_EXPERIENCE = ("(experience_id IS NULL OR {ADM} OR EXISTS (SELECT 1 FROM activity.experiences e "
                 "WHERE e.id = experience_id AND e.creator_uid = {U}))")
IN_RENOVATION = ("(renovation_id IS NULL OR {ADM} OR EXISTS (SELECT 1 FROM activity.renovations r "
                 "WHERE r.id = renovation_id AND r.creator_uid = {U}) OR EXISTS ("
                 "SELECT 1 FROM activity.renovation_participants p "
                 "WHERE p.renovation_id = upload_intents.renovation_id AND p.user_uid = {U}))")


def _insert_policy(rules):
    return create_policy_sql('intents_insert', TABLE, 'INSERT',
                             with_check=f"(user_uid = {{U}} AND status = 'pending' AND {rules}) OR {{SYS}}")


FORWARD_SQL = [
    f'ALTER TABLE {TABLE} ADD CONSTRAINT {FK_NAME} FOREIGN KEY (renovation_id) REFERENCES activity.renovations (id) '
    f'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    drop_policy_sql('intents_insert', TABLE),
    _insert_policy(f'{OWN_EXPERIENCE} AND {IN_RENOVATION}'),
]
REVERSE_SQL = [
    drop_policy_sql('intents_insert', TABLE),
    _insert_policy(OWN_EXPERIENCE),
    f'ALTER TABLE {TABLE} DROP CONSTRAINT {FK_NAME}',
]


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_galician_aranese_portuguese"),
        ("experiences", "0004_condition_vote_delete"),
        ("refuges", "0011_refuge_media_renovation"),
        ("renovations", "0002_finished_at"),
        ("uploads", "0003_taken_at"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="uploadintent",
            name="upload_intents_target_ck",
        ),
        migrations.RemoveConstraint(
            model_name="uploadintent",
            name="upload_intents_shape_ck",
        ),
        migrations.AddField(
            model_name="uploadintent",
            name="renovation",
            field=models.ForeignKey(
                blank=True,
                db_column="renovation_id",
                db_constraint=False,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                related_name="+",
                to="renovations.renovation",
            ),
        ),
        migrations.AlterField(
            model_name="uploadintent",
            name="target",
            field=models.CharField(
                choices=[
                    ("refuge", "Refuge"),
                    ("experience", "Experience"),
                    ("renovation", "Renovation"),
                    ("avatar", "Avatar"),
                ],
                max_length=10,
            ),
        ),
        migrations.AddIndex(
            model_name="uploadintent",
            index=models.Index(
                condition=models.Q(("renovation__isnull", False)),
                fields=["renovation"],
                name="upload_intents_renovation_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="uploadintent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("target__in", ["refuge", "experience", "renovation", "avatar"])
                ),
                name="upload_intents_target_ck",
            ),
        ),
        migrations.AddConstraint(
            model_name="uploadintent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("target", "avatar"),
                        models.Q(("refuge__isnull", False), _negated=True),
                        models.Q(("experience__isnull", False), _negated=True),
                        models.Q(("renovation__isnull", False), _negated=True),
                    ),
                    models.Q(
                        ("target", "refuge"),
                        ("refuge__isnull", False),
                        models.Q(("experience__isnull", False), _negated=True),
                        models.Q(("renovation__isnull", False), _negated=True),
                    ),
                    models.Q(
                        ("target", "experience"),
                        ("refuge__isnull", False),
                        ("experience__isnull", False),
                        models.Q(("renovation__isnull", False), _negated=True),
                    ),
                    models.Q(
                        ("target", "renovation"),
                        ("refuge__isnull", False),
                        models.Q(("experience__isnull", False), _negated=True),
                        ("renovation__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="upload_intents_shape_ck",
            ),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
