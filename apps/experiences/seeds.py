"""Seed d'`experiences`: dues valoracions d'un refugi (la mitjana la calcula el *trigger*) i una foto adjunta."""
from datetime import date

from django.db.models.functions import Now

from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_uid
from apps.experiences.models import Experience
from apps.refuges.models import RefugeMedia

REQUIRES = ('core',)

CLEANUP = [
    ('activity.experiences', f'{OF_SEED_REFUGE} OR starts_with(creator_uid, %(uid)s)'),
]


def load(s):
    for name, user, condition, visited_on in (('experiencia-anna', 'anna', 3, date(2026, 8, 15)),
                                              ('experiencia-biel', 'biel', 1, None)):
        s.create(Experience, id=seed_id(name), refuge_id=seed_id('llac'), creator_id=seed_uid(user),
                 comment=f'Experiència de prova de {user}', condition=condition, visited_on=visited_on)
    s.create(RefugeMedia, key=s.media_key('llac', 'foto-experiencia'), refuge_id=seed_id('llac'),
             creator_id=seed_uid('anna'), experience_id=seed_id('experiencia-anna'), media_type='image',
             content_type='image/webp', width=800, height=600, size_bytes=4096, rights_confirmed_at=Now())
