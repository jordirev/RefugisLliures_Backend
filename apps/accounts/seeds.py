"""Seed d'`accounts`: avatar, refugis preferits i refugis visitats."""
from datetime import date

from apps.accounts.models import FavouriteRefuge, UserAvatar, VisitedRefuge
from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_uid

REQUIRES = ('core',)

CLEANUP = [
    ('users.user_favourite_refuges', f'starts_with(user_uid, %(uid)s) OR {OF_SEED_REFUGE}'),
    ('users.user_visited_refuges', f'starts_with(user_uid, %(uid)s) OR {OF_SEED_REFUGE}'),
    ('users.user_avatars', 'starts_with(user_uid, %(uid)s)'),
]


def load(s):
    key = f"users-avatars/{seed_uid('anna')}/{seed_id('avatar-anna')}.webp"
    s.create(UserAvatar, key=key, user_id=seed_uid('anna'), content_type='image/webp', width=256, height=256,
             size_bytes=2048)
    for user, refuge in (('anna', 'llac'), ('anna', 'cim'), ('biel', 'llac')):
        s.create(FavouriteRefuge, user_id=seed_uid(user), refuge_id=seed_id(refuge))
    for user, refuge, visited_on in (('anna', 'vall', date(2026, 7, 4)), ('biel', 'llac', None)):
        s.create(VisitedRefuge, user_id=seed_uid(user), refuge_id=seed_id(refuge), visited_on=visited_on)
