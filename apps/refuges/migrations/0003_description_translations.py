from django.db import migrations, models
from django.db.models import Value

from apps.core.migration_utils import PostgresRunSQL

# Una llista o un text JSON farien fallar la lectura de tots els refugis (l'ORM no expressa `jsonb_typeof`).
CHECK = 'ALTER TABLE refuges.refuges ADD CONSTRAINT refuges_translations_ck ' \
        "CHECK (jsonb_typeof(description_translations) = 'object')"


class Migration(migrations.Migration):

    dependencies = [
        ('refuges', '0002_refuge_media_experience'),
    ]

    operations = [
        migrations.AddField(
            model_name='refuge',
            name='description_translations',
            field=models.JSONField(blank=True, db_default=Value({}, models.JSONField()), default=dict),
        ),
        PostgresRunSQL(sql=[CHECK],
                       reverse_sql=['ALTER TABLE refuges.refuges DROP CONSTRAINT refuges_translations_ck']),
    ]
