import django.db.models.deletion
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, drop_policy_sql
from apps.core.rls import create_policy_sql

TABLE = 'refuges.refuge_media'
FK_NAME = 'refuge_media_renovation_id_fk'
OWN_EXPERIENCE = ("(experience_id IS NULL OR EXISTS (SELECT 1 FROM activity.experiences e "
                 "WHERE e.id = experience_id AND e.creator_uid = {U}))")
IN_RENOVATION = ("(renovation_id IS NULL OR EXISTS (SELECT 1 FROM activity.renovations r "
                 "WHERE r.id = renovation_id AND r.creator_uid = {U}) OR EXISTS ("
                 "SELECT 1 FROM activity.renovation_participants p "
                 "WHERE p.renovation_id = refuge_media.renovation_id AND p.user_uid = {U}))")


def _insert_policy(rules):
    return create_policy_sql('media_insert', TABLE, 'INSERT',
                             with_check=f"(creator_uid = {{U}} AND status = 'visible' AND {rules}) OR {{ADM}} OR {{SYS}}")


FORWARD_SQL = [
    f'ALTER TABLE {TABLE} ADD CONSTRAINT {FK_NAME} FOREIGN KEY (renovation_id) REFERENCES activity.renovations (id) '
    f'ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED',
    drop_policy_sql('media_insert', TABLE),
    _insert_policy(f'{OWN_EXPERIENCE} AND {IN_RENOVATION}'),
]
REVERSE_SQL = [
    drop_policy_sql('media_insert', TABLE),
    _insert_policy(OWN_EXPERIENCE),
    f'ALTER TABLE {TABLE} DROP CONSTRAINT {FK_NAME}',
]


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_galician_aranese_portuguese"),
        ("experiences", "0004_condition_vote_delete"),
        ("refuges", "0010_galician_aranese_portuguese"),
        ("renovations", "0002_finished_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="refugemedia",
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
        migrations.AddIndex(
            model_name="refugemedia",
            index=models.Index(
                condition=models.Q(("renovation__isnull", False)),
                fields=["renovation"],
                name="refuge_media_renovation_idx",
            ),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
