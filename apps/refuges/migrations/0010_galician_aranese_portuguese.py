"""
Afegeix la descripció en gallec, aranès i portuguès als refugis que ja són a la BD.

La traducció només val per al text que tradueix: la rep el refugi que té exactament la descripció del catàleg. Si una
proposta aprovada l'ha canviada, el refugi es queda com està. La resta de traduccions no es toquen.

Amb la BD buida no fa res: `load_refuges` ja carrega el catàleg sencer. La reversa conserva les traduccions, que el codi
anterior ignora.
"""
import json
from pathlib import Path

from django.db import migrations

CATALOG = Path(__file__).resolve().parents[1] / 'data' / 'final_data_refuges.json'
LANGUAGES = ('gl', 'oc', 'pt')


def read():
    return json.loads(CATALOG.read_text(encoding='utf-8'))


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    texts = {}
    for record in read():
        new = {lang: record['description_translations'][lang] for lang in LANGUAGES
               if lang in record['description_translations']}
        if record['description'] and new:
            texts[record['description']] = json.dumps(new, ensure_ascii=False)
    with schema_editor.connection.cursor() as cur:
        cur.execute("""
            UPDATE refuges.refuges r
               SET description_translations = r.description_translations || t.new,
                   description_translation_hashes = r.description_translation_hashes || (
                       SELECT jsonb_object_agg(lang, md5(r.description)) FROM jsonb_object_keys(t.new) AS lang)
              FROM (SELECT base, new::jsonb AS new FROM unnest(%s::text[], %s::text[]) AS u (base, new)) t
             WHERE r.description = t.base""", [list(texts), list(texts.values())])


class Migration(migrations.Migration):

    dependencies = [('refuges', '0009_description_translation_hashes')]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
