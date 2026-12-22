"""Seed de `renovations`: una reforma futura amb participant i expulsat, i una d'acabada."""
from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_uid
from apps.renovations.models import Renovation, RenovationExpelled, RenovationGroupLink, RenovationParticipant

REQUIRES = ('core',)

_OF_SEED = f'(SELECT id FROM activity.renovations WHERE {OF_SEED_REFUGE})'
CLEANUP = [
    ('activity.renovation_expelled', f'starts_with(user_uid, %(uid)s) OR renovation_id IN {_OF_SEED}'),
    ('activity.renovation_participants', f'starts_with(user_uid, %(uid)s) OR renovation_id IN {_OF_SEED}'),
    ('activity.renovations', f'{OF_SEED_REFUGE} OR starts_with(creator_uid, %(uid)s)'),
]


def load(s):
    for name, refuge, start, end in (('reforma-futura', 'llac', 20, 25), ('reforma-passada', 'cim', -25, -20)):
        renovation = s.create(Renovation, id=seed_id(name), refuge_id=seed_id(refuge), creator_id=seed_uid('anna'),
                              ini_date=s.day(start), fin_date=s.day(end), description=f'Reforma de prova «{name}»',
                              materials_needed='Fusta i claus')
        s.create(RenovationGroupLink, renovation=renovation, group_link=f'https://seed.invalid/grup/{name}')
        s.create(RenovationParticipant, renovation=renovation, user_id=seed_uid('biel'))
    s.create(RenovationExpelled, renovation_id=seed_id('reforma-futura'), user_id=seed_uid('carla'))
