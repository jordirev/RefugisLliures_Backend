import json
from pathlib import Path

from django.db import migrations

DATA = Path(__file__).resolve().parents[1] / 'data'
COLUMNS = ('name', 'surname', 'type', 'altitude', 'places', 'description', 'region', 'departement')
AMENITIES = ('manque_un_mur', 'cheminee', 'poele', 'couvertures', 'latrines', 'bois', 'eau', 'matelas', 'couchage',
             'bas_flancs', 'lits', 'mezzanine_etage')
REFERENCES = """
    SELECT c.conrelid::regclass::text, a.attname FROM pg_constraint c
      JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
     WHERE c.contype = 'f' AND c.confrelid = 'refuges.refuges'::regclass
       AND c.conrelid NOT IN ('refuges.refuge_amenities'::regclass, 'refuges.refuge_links'::regclass)"""


def read(name):
    return json.loads((DATA / name).read_text(encoding='utf-8'))


def edited_fields(cur):
    cur.execute("SELECT refuge_id, jsonb_object_keys(payload) FROM proposals.refuge_proposals "
                "WHERE status = 'approved' AND action = 'update' AND refuge_id IS NOT NULL")
    edited = {}
    for refuge_id, field in cur.fetchall():
        edited.setdefault(refuge_id, set()).add(field)
    return edited


def update(cur, refuge_id, record, condition, edited):
    values = {column: record.get(column) for column in COLUMNS if column not in edited}
    if 'description' not in edited:
        values['description_translations'] = json.dumps(record['description_translations'], ensure_ascii=False)
    sets = [f'{column} = %({column})s' for column in values]
    if 'coord' not in edited:
        sets.append('coord = ST_SetSRID(ST_MakePoint(%(long)s, %(lat)s), 4326)::geography')
    if not edited & {'condition', 'info_comp'}:
        sets.append('condition = CASE WHEN num_contributed_conditions = 0 THEN %(condition)s ELSE condition END')
    if not edited:
        values['modified_at'] = record.get('modified_at')
        sets.append('modified_at = %(modified_at)s')
    if sets:
        cur.execute(f"UPDATE refuges.refuges SET {', '.join(sets)} WHERE id = %(id)s",
                    {**values, **record['coord'], 'condition': condition, 'id': refuge_id})
    if 'info_comp' not in edited:
        write_amenities(cur, refuge_id, record)


def write_amenities(cur, refuge_id, record):
    columns = ', '.join(AMENITIES)
    cur.execute(f"INSERT INTO refuges.refuge_amenities (refuge_id, {columns}) "
                f"VALUES (%s{', %s' * len(AMENITIES)}) ON CONFLICT (refuge_id) DO UPDATE "
                f"SET ({columns}) = ROW({', '.join(f'EXCLUDED.{a}' for a in AMENITIES)})",
                [refuge_id, *(bool(record['info_comp'].get(a)) for a in AMENITIES)])


def create(cur, record, condition):
    cur.execute("""
        INSERT INTO refuges.refuges (name, surname, type, altitude, places, description, description_translations,
                                     region, departement, modified_at, condition, coord)
        VALUES (%(name)s, %(surname)s, %(type)s, %(altitude)s, %(places)s, %(description)s, %(translations)s,
                %(region)s, %(departement)s, %(modified_at)s, %(condition)s,
                ST_SetSRID(ST_MakePoint(%(long)s, %(lat)s), 4326)::geography) RETURNING id""", {
        **{column: record.get(column) for column in COLUMNS}, **record['coord'],
        'modified_at': record.get('modified_at'), 'condition': condition,
        'translations': json.dumps(record['description_translations'], ensure_ascii=False)})
    refuge_id = cur.fetchone()[0]
    write_amenities(cur, refuge_id, record)
    return refuge_id


def write_links(cur, records):
    cur.execute('DELETE FROM refuges.refuge_links WHERE refuge_id = ANY(%s)', [[pk for pk, _ in records]])
    cur.executemany('INSERT INTO refuges.refuge_links (url, refuge_id, position) VALUES (%s, %s, %s) '
                    'ON CONFLICT (url) DO NOTHING',
                    [(url, pk, i) for pk, record in records for i, url in enumerate(record['links'])])


def has_user_content(cur, refuge_id, references):
    for table, column in references:
        cur.execute(f'SELECT EXISTS (SELECT 1 FROM {table} WHERE {column} = %s)', [refuge_id])
        if cur.fetchone()[0]:
            return True
    return False


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    from apps.refuges.management.commands.load_refuges import puntua_refugi

    with schema_editor.connection.cursor() as cur:
        cur.execute('SELECT url, refuge_id FROM refuges.refuge_links')
        owner = dict(cur.fetchall())
        if not owner:
            return
        records, changes, edited = read('final_data_refuges.json'), read('canvis_2026_12.json'), edited_fields(cur)
        cur.execute(REFERENCES)
        references = cur.fetchall()

        for gone in changes['surten']:
            refuge_id = next((owner[url] for url in gone['links'] if url in owner), None)
            if refuge_id is None:
                continue
            if not has_user_content(cur, refuge_id, references):
                cur.execute('DELETE FROM refuges.refuges WHERE id = %s', [refuge_id])
                owner = {url: pk for url, pk in owner.items() if pk != refuge_id}
            elif gone['motiu'] == 'desaparegut' and 'type' not in edited.get(refuge_id, ()):
                cur.execute("UPDATE refuges.refuges SET type = 'fermée' WHERE id = %s", [refuge_id])

        linked, moved = [], set(changes['enllacos_moguts'])
        for record in records:
            condition = float(puntua_refugi(record['info_comp'])[0])
            own = [url for url in record['links'] if url not in moved]
            refuge_id = next((owner[url] for url in own if url in owner), None)
            if refuge_id is not None:
                update(cur, refuge_id, record, condition, edited.get(refuge_id, set()))
            elif own:
                continue
            else:
                refuge_id = create(cur, record, condition)
            if 'links' not in edited.get(refuge_id, ()):
                linked.append((refuge_id, record))
        write_links(cur, linked)


class Migration(migrations.Migration):

    dependencies = [
        ('refuges', '0003_description_translations'),
        ('proposals', '0001_initial'),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
