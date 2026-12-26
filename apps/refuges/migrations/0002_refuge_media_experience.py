import django.db.models.deletion
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, drop_policy_sql
from apps.core.rls import create_policy_sql

MEDIA = 'refuges.refuge_media'
FK_NAME = 'refuge_media_experience_id_fk'

NEW_INSERT = create_policy_sql(
    'media_insert', MEDIA, 'INSERT',
    with_check="(creator_uid = {U} AND status = 'visible' AND (experience_id IS NULL OR EXISTS ("
               "SELECT 1 FROM activity.experiences e WHERE e.id = experience_id AND e.creator_uid = {U}))) "
               "OR {ADM} OR {SYS}")
OLD_INSERT = create_policy_sql('media_insert', MEDIA, 'INSERT',
                               with_check="(creator_uid = {U} AND status = 'visible') OR {ADM} OR {SYS}")

FORWARD_SQL = [
    f'ALTER TABLE {MEDIA} ADD CONSTRAINT {FK_NAME} FOREIGN KEY (experience_id) REFERENCES activity.experiences (id) '
    f'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED',
    drop_policy_sql('media_insert', MEDIA),
    NEW_INSERT,
]
REVERSE_SQL = [
    drop_policy_sql('media_insert', MEDIA),
    OLD_INSERT,
    f'ALTER TABLE {MEDIA} DROP CONSTRAINT {FK_NAME}',
]


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0002_user_lists'),
        ('experiences', '0001_initial'),
        ('refuges', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='refugemedia',
            name='experience',
            field=models.ForeignKey(blank=True, db_column='experience_id', db_constraint=False, db_index=False, null=True, on_delete=django.db.models.deletion.DO_NOTHING, related_name='media', to='experiences.experience'),
        ),
        migrations.AddIndex(
            model_name='refugemedia',
            index=models.Index(condition=models.Q(('experience__isnull', False)), fields=['experience'], name='refuge_media_experience_idx'),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
