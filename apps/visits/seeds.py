"""Seed de `visits`: una visita passada (la d'ahir, que recull el procés diari) i dues de futures."""
from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_uid
from apps.visits.models import RefugeVisit, VisitParticipant

REQUIRES = ('core',)

CLEANUP = [
    ('activity.refuge_visit_participants', 'starts_with(user_uid, %(uid)s) OR visit_id IN '
     f'(SELECT id FROM activity.refuge_visits WHERE {OF_SEED_REFUGE})'),
    ('activity.refuge_visits', OF_SEED_REFUGE),
]

VISITS = {
    'visita-ahir': ('vall', -1, {'anna': 2}),
    'visita-dema': ('llac', 1, {'anna': 2, 'biel': 3}),
    'visita-mes': ('llac', 30, {'biel': 1}),
}


def load(s):
    for name, (refuge, offset, participants) in VISITS.items():
        visit = s.create(RefugeVisit, id=seed_id(name), refuge_id=seed_id(refuge), visit_date=s.day(offset))
        for user, num_visitors in participants.items():
            s.create(VisitParticipant, visit=visit, user_id=seed_uid(user), num_visitors=num_visitors)
