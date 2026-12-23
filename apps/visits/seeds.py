"""Seed de `visits`: una visita passada (la d'ahir, que recull el procés diari) i dues de futures."""
from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_uid
from apps.visits.models import VisitParticipant

REQUIRES = ('core',)

CLEANUP = [
    ('activity.visit_participants', f'starts_with(user_uid, %(uid)s) OR {OF_SEED_REFUGE}'),
]

VISITS = [
    ('vall', -1, {'anna': 2}),
    ('llac', 1, {'anna': 2, 'biel': 3}),
    ('llac', 30, {'biel': 1}),
]


def load(s):
    for refuge, offset, participants in VISITS:
        for user, num_visitors in participants.items():
            s.create(VisitParticipant, refuge_id=seed_id(refuge), visit_date=s.day(offset), user_id=seed_uid(user),
                     num_visitors=num_visitors)
