"""Marques de les dades de prova i l'objecte `Seed` que reben els `load(s)` de cada app."""
import hashlib
import uuid
from collections import Counter
from datetime import timedelta

from apps.core.timezone_utils import get_madrid_today

DB = 'migrator'      # propietari de les taules: les seeds també omplen el que el rol `app` no pot escriure

UID_PREFIX = 'seed-'
ID_PREFIX = '5eed0000-0000-7000-8000-'      # UUID v7 vàlid amb una data de l'any 5276: `uuidv7()` no el generarà mai
NAME_PREFIX = '[seed] '

# Condicions SQL de `CLEANUP` (els paràmetres els posa `runner`). Un refugi nascut d'una proposta aprovada té un id de la
# BD: per això els seus fills es busquen pel refugi i no pel prefix de l'id.
IS_SEED_REFUGE = 'starts_with(id::text, %(id)s) OR starts_with(name, %(name)s)'
OF_SEED_REFUGE = f'refuge_id IN (SELECT id FROM refuges.refuges WHERE {IS_SEED_REFUGE})'


def mentions_seed_refuge(column):
    """`column` (text) conté l'id d'un refugi de prova, encara que la fila ja no hi apunti."""
    return (f'position(%(id)s in {column}) > 0 OR EXISTS (SELECT 1 FROM refuges.refuges seeded WHERE '
            f'starts_with(seeded.name, %(name)s) AND position(seeded.id::text in {column}) > 0)')


class SeedError(Exception):
    """La seed no es pot executar (BD no permesa, app desconeguda...)."""


def seed_uid(name):
    return f'{UID_PREFIX}{name}'


def seed_name(name):
    return f'{NAME_PREFIX}{name}'


def seed_id(name):
    """Id determinista: la mateixa etiqueta dona sempre el mateix id (es pot fer servir en una URL sense buscar-lo)."""
    return uuid.UUID(ID_PREFIX + hashlib.sha256(name.encode()).hexdigest()[:12])


class Seed:
    """Crea files a la BD i en porta el compte per taula."""

    def __init__(self):
        self.created = Counter()
        self.today = get_madrid_today()

    def day(self, offset):
        return self.today + timedelta(days=offset)

    def create(self, model, **fields):
        row = model.objects.using(DB).create(**fields)
        self.created[model._meta.db_table.replace('"', '')] += 1
        return row

    def media_key(self, refuge, name):
        return f'refugis-lliures/{seed_id(refuge)}/{seed_id(name)}.webp'
