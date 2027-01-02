from typing import Optional

from django.contrib.postgres.expressions import ArraySubquery
from django.db import connection
from django.db.models import OuterRef, Subquery
from django.db.models.functions import JSONObject

from apps.core.ids import parse_uuid
from apps.refuges.models import RefugeMedia
from apps.refuges.selectors import cover_photos

from .models import FavouriteRefuge, UserAccount, UserAvatar, UserPublicProfile, VisitedRefuge

LIST_MODELS = {'favourite': FavouriteRefuge, 'visited': VisitedRefuge}
LONG_TEXTS = ('refuge__description', 'refuge__description_translations', 'refuge__description_translation_hashes')


def get_user(uid: str) -> Optional[UserAccount]:
    if not uid:
        return None
    return UserAccount.objects.filter(pk=uid).first()


def _avatar_json(outer: str = 'pk'):
    return Subquery(
        UserAvatar.objects.filter(user_id=OuterRef(outer))
        .annotate(data=JSONObject(key='key', thumb_key='thumb_key', content_type='content_type', width='width',
                                  height='height', blurhash='blurhash', uploaded_at='uploaded_at'))
        .values('data')[:1])


def get_own_profile(uid: str) -> Optional[UserAccount]:
    def ids(model):
        return ArraySubquery(model.objects.filter(user_id=OuterRef('pk')).order_by('-created_at', '-refuge_id')
                             .values('refuge_id'))

    photo_keys = ArraySubquery(RefugeMedia.objects.filter(creator_id=OuterRef('pk'))
                               .order_by('-uploaded_at', '-key').values('key'))
    return (UserAccount.objects.filter(pk=uid).select_related('public_profile')
            .annotate(favourite_ids=ids(FavouriteRefuge), visited_ids=ids(VisitedRefuge), photo_keys=photo_keys,
                      avatar_json=_avatar_json())
            .first())


def _public_profiles():
    return UserPublicProfile.objects.annotate(avatar_json=_avatar_json())


def get_public_profile(uid: str) -> Optional[UserPublicProfile]:
    return _public_profiles().filter(pk=uid).first()


def list_public_profiles(uids: list) -> list:
    found = {profile.pk: profile for profile in _public_profiles().filter(pk__in=uids)}
    return [found[uid] for uid in uids if uid in found]


def get_avatar(uid: str) -> Optional[UserAvatar]:
    return UserAvatar.objects.filter(user_id=uid).first()


def list_refuges(kind: str, uid: str) -> list:
    rows = list(LIST_MODELS[kind].objects.filter(user_id=uid).select_related('refuge')
                .defer(*LONG_TEXTS).order_by('-created_at', '-refuge_id'))
    first = first_visible_media([r.refuge_id for r in rows])
    return [(r, first.get(r.refuge_id)) for r in rows]


def first_visible_media(refuge_ids: list) -> dict:
    if not refuge_ids:
        return {}
    covers = cover_photos(RefugeMedia.objects.filter(refuge_id__in=refuge_ids, status='visible'))
    return {m.refuge_id: m for m in covers}


def get_refuge_with_first_media(refuge_id):
    from apps.refuges.models import Refuge
    pk = parse_uuid(refuge_id)
    refuge = Refuge.objects.filter(pk=pk).first() if pk else None
    if refuge is None:
        return None
    return refuge, first_visible_media([refuge.pk]).get(refuge.pk)


def get_profile_counts(uid: str) -> dict:
    from apps.renovations.selectors import RENOVATED_REFUGES_SQL
    with connection.cursor() as cur:
        cur.execute(
            f'SELECT (SELECT count(*) FROM activity.experiences WHERE creator_uid = %s), {RENOVATED_REFUGES_SQL}',
            [uid, uid, uid])
        shared, renovated = cur.fetchone()
    return {'num_shared_experiences': int(shared), 'num_renovated_refuges': int(renovated)}
