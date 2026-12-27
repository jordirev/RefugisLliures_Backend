import json
from pathlib import Path

from django.db import migrations

CATALOG = Path(__file__).resolve().parents[1] / 'data' / 'final_data_refuges.json'


def read():
    return json.loads(CATALOG.read_text(encoding='utf-8'))


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    texts = {r['description']: r['description_translations']['eu'] for r in read()
             if 'eu' in r['description_translations']}
    with schema_editor.connection.cursor() as cur:
        cur.execute("UPDATE refuges.refuges r "
                    "SET description_translations = r.description_translations || jsonb_build_object('eu', t.eu) "
                    "FROM unnest(%s::text[], %s::text[]) AS t (base, eu) WHERE r.description = t.base",
                    [list(texts), list(texts.values())])


class Migration(migrations.Migration):

    dependencies = [('refuges', '0004_catalog_2026_12')]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
