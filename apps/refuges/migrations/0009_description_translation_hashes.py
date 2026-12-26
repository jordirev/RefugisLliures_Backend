from django.db import migrations, models
from django.db.models import Value

from apps.core.migration_utils import PostgresRunSQL

CHECK = 'ALTER TABLE refuges.refuges ADD CONSTRAINT refuges_translation_hashes_ck ' \
        "CHECK (jsonb_typeof(description_translation_hashes) = 'object')"

# Fins ara, canviar la descripció buidava les traduccions: les que hi ha són del text actual, escrit en francès. Un refugi
# amb text i sense traduccions es queda sense hashes, és a dir, pendent en tots els idiomes.
FILL = """
UPDATE refuges.refuges r
   SET description_translation_hashes = jsonb_build_object('fr', md5(r.description)) || (
       SELECT jsonb_object_agg(lang, md5(r.description)) FROM jsonb_object_keys(r.description_translations) AS lang)
 WHERE r.description <> '' AND r.description_translations <> '{}'
"""


class Migration(migrations.Migration):

    dependencies = [('refuges', '0008_condition_seed')]

    operations = [
        migrations.AddField(
            model_name='refuge',
            name='description_translation_hashes',
            field=models.JSONField(blank=True, db_default=Value({}, models.JSONField()), default=dict),
        ),
        PostgresRunSQL(sql=[CHECK, FILL],
                       reverse_sql=['ALTER TABLE refuges.refuges DROP CONSTRAINT refuges_translation_hashes_ck']),
    ]
