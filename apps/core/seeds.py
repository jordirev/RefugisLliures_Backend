"""Seed base: els usuaris i els refugis que fan servir totes les altres seeds."""
from django.contrib.gis.geos import Point
from django.db.models.functions import Now

from apps.accounts.models import UserAccount, UserPublicProfile
from apps.core.seeding import IS_SEED_REFUGE, seed_id, seed_name, seed_uid
from apps.refuges.models import Refuge, RefugeAmenities
from apps.refuges.translations import translation_hashes

REQUIRES = ()

ADULT = {'age_confirmed_at': Now(), 'age_threshold': 16}
USERS = {
    'anna': ADULT,
    'biel': ADULT,
    'carla': ADULT,
    'admin': ADULT,                                                     # el rol és al token, no a la BD
    'sense-edat': {},                                                   # 403 `age_not_confirmed`
    'bloquejat': {**ADULT, 'is_blocked': True, 'blocked_reason': 'strikes', 'blocked_at': Now(),
                  'moderation_strikes': 3},
}
# Al mig de l'Atlàntic: lluny de qualsevol refugi real, així cap cerca per proximitat ni detecció de duplicats els barreja.
REFUGES = {
    'llac': {'lat': 30.0, 'long': -40.0, 'altitude': 2100, 'places': 8, 'type_id': 'non gardé'},
    'cim': {'lat': 31.0, 'long': -41.0, 'altitude': 2900, 'places': 4, 'type_id': 'orri'},
    'vall': {'lat': 32.0, 'long': -42.0, 'altitude': 1200, 'places': None, 'type_id': 'fermée'},
}

CLEANUP = [
    ('refuges.refuges', IS_SEED_REFUGE),
    ('users.users', 'starts_with(uid, %(uid)s)'),
]


def load(s):
    for name, fields in USERS.items():
        s.create(UserAccount, uid=seed_uid(name), **fields)
        s.create(UserPublicProfile, user_id=seed_uid(name), username=f'Seed {name}')
    for name, fields in REFUGES.items():
        fields = dict(fields)
        coord = Point(fields.pop('long'), fields.pop('lat'), srid=4326)
        refuge = s.create(Refuge, id=seed_id(name), name=seed_name(name), coord=coord,
                          description=f'Refugi de prova «{name}»',
                          description_translations={'ca': f'«{name}» en català', 'en': f'«{name}» in English'},
                          description_translation_hashes=translation_hashes(f'Refugi de prova «{name}»', ('ca', 'en')),
                          region='Seed', departement='Seed', condition=1.0, **fields)
        s.create(RefugeAmenities, refuge=refuge, cheminee=name == 'llac', eau=name != 'cim')
