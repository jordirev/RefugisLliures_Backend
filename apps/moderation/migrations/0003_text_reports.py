"""
Denúncies de textos (experiències, dubtes i respostes) a la mateixa taula que les de mitjans
(docs/design/postgres-schema.md §2.20-§2.21): `content_type`, `content_id` i `content_text`, i `media_key` només per als
mitjans. Les files que hi ha queden amb `content_type = 'media'`.

En esborrar un usuari, el *trigger* també esborra les denúncies dels seus textos, que en porten una còpia; les
`legal_hold` es conserven, com les dels mitjans.

La reversa falla en veu alta si hi ha cap denúncia de text (no té `media_key`): cal decidir a mà què se'n fa.
"""
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL

_USER_TRIGGER = """CREATE OR REPLACE FUNCTION users.fn_users_detach_legal_hold() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN%s
  UPDATE moderation.media_reports SET reporter_uid = NULL, anonymized_at = now()
   WHERE reporter_uid = OLD.uid AND legal_hold;
  UPDATE audit.audit_logs
     SET actor_uid = CASE WHEN actor_uid = OLD.uid THEN NULL ELSE actor_uid END,
         subject_uid = CASE WHEN subject_uid = OLD.uid THEN NULL ELSE subject_uid END
   WHERE legal_hold AND (actor_uid = OLD.uid OR subject_uid = OLD.uid);
  RETURN OLD;
END $$"""
_DELETE_TEXTS = """
  DELETE FROM moderation.media_reports
   WHERE media_creator_uid = OLD.uid AND content_type <> 'media' AND NOT legal_hold;"""


class Migration(migrations.Migration):

    dependencies = [
        ('moderation', '0002_unique_pending_auto_report'),
    ]

    operations = [
        migrations.AddField(
            model_name='mediareport',
            name='content_id',
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='mediareport',
            name='content_text',
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='mediareport',
            name='content_type',
            field=models.CharField(choices=[('media', 'Media'), ('experience', 'Experience'), ('doubt', 'Doubt'), ('answer', 'Answer')], db_default='media', max_length=10),
        ),
        migrations.AddField(
            model_name='moderationnotice',
            name='content_id',
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='moderationnotice',
            name='content_type',
            field=models.CharField(choices=[('media', 'Media'), ('experience', 'Experience'), ('doubt', 'Doubt'), ('answer', 'Answer')], db_default='media', max_length=10),
        ),
        migrations.AlterField(
            model_name='mediareport',
            name='media_key',
            field=models.CharField(blank=True, max_length=500, null=True),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('content_id__isnull', True), ('content_text__isnull', True), ('content_type', 'media'), ('media_key__isnull', False)), models.Q(('content_id__isnull', False), ('content_text__isnull', False), ('content_type__in', ('experience', 'doubt', 'answer')), ('media_key__isnull', True)), _connector='OR'), name='media_reports_content_ck'),
        ),
        migrations.AddConstraint(
            model_name='mediareport',
            constraint=models.UniqueConstraint(condition=models.Q(('content_id__isnull', False), ('reporter__isnull', False)), fields=('content_type', 'content_id', 'reporter'), name='media_reports_unique_text_uq'),
        ),
        migrations.AddConstraint(
            model_name='moderationnotice',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('content_id__isnull', True), ('content_type', 'media')), models.Q(('content_id__isnull', False), ('content_type__in', ('experience', 'doubt', 'answer')), ('media_key__isnull', True)), _connector='OR'), name='moderation_notices_content_ck'),
        ),
        PostgresRunSQL(sql=[_USER_TRIGGER % _DELETE_TEXTS], reverse_sql=[_USER_TRIGGER % '']),
    ]
