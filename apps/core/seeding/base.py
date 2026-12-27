import hashlib
import uuid
from collections import Counter
from datetime import timedelta

from apps.core.timezone_utils import get_madrid_today

DB = 'migrator'

UID_PREFIX = 'seed-'
ID_PREFIX = '5eed0000-0000-7000-8000-'
NAME_PREFIX = '[seed] '

IS_SEED_REFUGE = 'starts_with(id::text, %(id)s) OR starts_with(name, %(name)s)'
OF_SEED_REFUGE = f'refuge_id IN (SELECT id FROM refuges.refuges WHERE {IS_SEED_REFUGE})'


def mentions_seed_refuge(column):
    return (f'position(%(id)s in {column}) > 0 OR EXISTS (SELECT 1 FROM refuges.refuges seeded WHERE '
            f'starts_with(seeded.name, %(name)s) AND position(seeded.id::text in {column}) > 0)')


class SeedError(Exception):
    pass


def seed_uid(name):
    return f'{UID_PREFIX}{name}'


def seed_name(name):
    return f'{NAME_PREFIX}{name}'


def seed_id(name):
    return uuid.UUID(ID_PREFIX + hashlib.sha256(name.encode()).hexdigest()[:12])


class Seed:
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
