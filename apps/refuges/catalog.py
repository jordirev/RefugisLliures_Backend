from typing import NamedTuple

from django.db import connection
from rest_framework.renderers import JSONRenderer
from rest_framework.utils.encoders import JSONEncoder

from . import selectors
from .serializers import row_to_dict

# Cada escriptura de Postgres crea una versió nova de la fila, amb un `xmin` que no es repeteix mentre el servidor viu.
FINGERPRINT_SQL = """
    SELECT concat_ws(' ', pg_postmaster_start_time()::text,
        (SELECT concat(count(*), '.', sum(hashtextextended(concat(ctid, '/', xmin), 0))) FROM refuges.refuges),
        (SELECT concat(count(*), '.', sum(hashtextextended(concat(ctid, '/', xmin), 0))) FROM refuges.refuge_amenities),
        (SELECT concat(count(*), '.', sum(hashtextextended(concat(ctid, '/', xmin), 0))) FROM refuges.refuge_links))
"""


class PublicRefuge(NamedTuple):
    pk_text: str
    altitude: int | None
    json_start: bytes


class Remembered(NamedTuple):
    fingerprint: str
    refuges: list


_memory = {}
_encode = JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode


def fingerprint() -> str:
    with connection.cursor() as cursor:
        cursor.execute(FINGERPRINT_SQL)
        return cursor.fetchone()[0]


def public_refuges(language: str) -> list:
    """Tots els refugis, rellegits si el catàleg ha canviat. Només el que veu tothom: res d'un usuari ni signat."""
    current, remembered = fingerprint(), _memory.get(language)
    if remembered and remembered.fingerprint == current:
        return remembered.refuges
    render = JSONRenderer().render
    refuges = [PublicRefuge(row.pk_text, row.altitude, render(row_to_dict(row)).removesuffix(b'}'))
               for row in selectors.search_refuges({}, language)]
    if fingerprint() == current:
        _memory[language] = Remembered(current, refuges)
    return refuges


def render_list(refuges: list, covers: dict | None) -> bytes:
    """Els mateixos bytes que el `JSONRenderer` de DRF; `covers` és `None` sense sessió."""
    if covers is None:
        items = [refuge.json_start + b'}' for refuge in refuges]
    else:
        media = {pk: _encode(item).replace('\u2028', '\\u2028').replace('\u2029', '\\u2029').encode()
                 for pk, item in covers.items()}
        items = [b'%b,"images_metadata":%b}' % (refuge.json_start, media.get(refuge.pk_text, b'[]'))
                 for refuge in refuges]
    return b'{"count":%d,"results":[%b]}' % (len(items), b','.join(items))
