"""Seed de `refuges`: enllaços i mitjans en els tres estats (visible, ocult pendent de revisió, retirat)."""
from django.db.models.functions import Now

from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_uid
from apps.refuges.models import MediaStatus, RefugeLink, RefugeMedia

REQUIRES = ('core',)

CLEANUP = [
    ('refuges.refuge_media', f'{OF_SEED_REFUGE} OR starts_with(creator_uid, %(uid)s)'),
    ('refuges.refuge_links', OF_SEED_REFUGE),
]

MEDIA = {
    'foto-anna': ('llac', 'anna', MediaStatus.VISIBLE),
    'foto-biel': ('llac', 'biel', MediaStatus.VISIBLE),
    'foto-oculta': ('llac', 'anna', MediaStatus.HIDDEN_PENDING_REVIEW),
    'foto-retirada': ('cim', 'biel', MediaStatus.REMOVED),
}


def load(s):
    for position, path in enumerate(('info', 'mapa')):
        s.create(RefugeLink, url=f'https://seed.invalid/llac/{path}', refuge_id=seed_id('llac'), position=position)
    for name, (refuge, user, status) in MEDIA.items():
        s.create(RefugeMedia, key=s.media_key(refuge, name), refuge_id=seed_id(refuge), creator_id=seed_uid(user),
                 media_type='image', content_type='image/webp', status=status, width=800, height=600, size_bytes=4096,
                 rights_confirmed_at=Now())
