from typing import Iterable, Optional

from django.contrib.postgres.expressions import ArraySubquery
from django.contrib.postgres.search import TrigramSimilarity
from django.contrib.gis.db.models import GeometryField
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.db.models import (
    Case, CharField, F, FloatField, Func, IntegerField, OuterRef, Prefetch, Q, QuerySet, Value, When)
from django.db.models.functions import Cast
from django.db.models.functions import Coalesce, Greatest

from apps.accounts.models import VisitedRefuge
from apps.core.ids import parse_uuid

from .models import Refuge, RefugeLink, RefugeMedia, RefugeType, norm_name


def media_visible_to(viewer_uid: Optional[str], is_admin: bool) -> Q:
    if is_admin:
        return Q()
    q = Q(status='visible')
    if viewer_uid:
        q |= Q(creator_id=viewer_uid)
    return q


SHOWN_AT = Case(When(taken_at__lte=F('uploaded_at'), then=F('taken_at')), default=F('uploaded_at'))
NEWEST_FIRST = (SHOWN_AT.desc(), '-uploaded_at', '-key')


def ordered_media(viewer_uid: Optional[str], is_admin: bool) -> QuerySet:
    return RefugeMedia.objects.filter(media_visible_to(viewer_uid, is_admin)).order_by(*NEWEST_FIRST)


def cover_photos(media: QuerySet) -> QuerySet:
    return media.filter(media_type='image').order_by('refuge_id', *NEWEST_FIRST).distinct('refuge_id')


def _with_links(qs: QuerySet) -> QuerySet:
    links = ArraySubquery(
        RefugeLink.objects.filter(refuge=OuterRef('pk')).order_by('position').values('url'))
    return qs.select_related('amenities').annotate(links_list=links)


def get_refuge(refuge_id) -> Optional[Refuge]:
    pk = parse_uuid(refuge_id)
    if pk is None:
        return None
    return _with_links(Refuge.objects.filter(pk=pk)).first()


def nearest_place(point: Point, radius_m: int) -> Optional[tuple]:
    return (Refuge.objects.filter(coord__dwithin=(point, D(m=radius_m))).filter(Q(region__gt='') | Q(departement__gt=''))
            .annotate(distance=Distance('coord', point)).order_by('distance', 'id')
            .values_list('region', 'departement').first())


def refuge_exists(refuge_id) -> bool:
    pk = parse_uuid(refuge_id)
    return pk is not None and Refuge.objects.filter(pk=pk).exists()


def get_refuge_media(refuge_id, viewer_uid: Optional[str] = None, is_admin: bool = False) -> list:
    return list(ordered_media(viewer_uid, is_admin).filter(refuge_id=refuge_id))


def get_visitor_uids_by_refuge(refuge_ids: Iterable) -> dict:
    out = {}
    rows = (VisitedRefuge.objects.filter(refuge_id__in=list(refuge_ids))
            .order_by('refuge_id', 'created_at', 'user_id').values_list('refuge_id', 'user_id'))
    for refuge_id, uid in rows:
        out.setdefault(refuge_id, []).append(uid)
    return out


def get_visitor_uids(refuge_id) -> list:
    pk = parse_uuid(refuge_id)
    if pk is None:
        return []
    return get_visitor_uids_by_refuge([pk]).get(pk, [])


def get_media_by_key(refuge_id, key: str) -> Optional[RefugeMedia]:
    pk = parse_uuid(refuge_id)
    if pk is None or chr(0) in key:                 # Postgres no admet NUL en un `text`: seria un 500, no un «no existeix»
        return None
    return RefugeMedia.objects.filter(pk=key, refuge_id=pk).first()


def _geometry(field):
    return Cast(F(field), GeometryField(srid=4326))


def list_map_points() -> list:
    return list(
        Refuge.objects.annotate(
            lat=Func(_geometry('coord'), function='ST_Y', output_field=FloatField()),
            lng=Func(_geometry('coord'), function='ST_X', output_field=FloatField()),
            geohash=Func(_geometry('coord'), Value(5), function='ST_GeoHash', output_field=CharField()),
        ).order_by('name', 'id').values('id', 'name', 'lat', 'lng', 'geohash'))


def refuge_type_codes() -> set:
    return set(RefugeType.objects.values_list('code', flat=True))


def has_active_filters(filters: dict) -> bool:
    return bool(
        (filters.get('name') or '').strip() or filters.get('type') or filters.get('condition')
        or any(filters.get(k) is not None for k in ('places_min', 'places_max', 'altitude_min', 'altitude_max')))


def filter_name_similar(qs: QuerySet, name: str) -> QuerySet:
    wanted = norm_name(Value(name))
    qs = qs.alias(name_n=norm_name(F('name')), surname_n=norm_name(F('surname')))
    # `surname IS NOT NULL` a cada braç (OR pla): sense ell el planificador no pot usar l'índex GIN parcial de l'àlies.
    return qs.filter(
        Q(name_n__trigram_similar=wanted) | Q(name_n__contains=wanted)
        | Q(surname__isnull=False, surname_n__trigram_similar=wanted)
        | Q(surname__isnull=False, surname_n__contains=wanted))


def search_queryset(filters: dict) -> QuerySet:
    qs = _with_links(Refuge.objects.all())

    name = (filters.get('name') or '').strip()
    if name:
        wanted = norm_name(Value(name))
        qs = filter_name_similar(qs, name)
        qs = qs.alias(similarity=Greatest(
            TrigramSimilarity(norm_name(F('name')), wanted),
            Coalesce(TrigramSimilarity(norm_name(F('surname')), wanted), 0.0))).order_by('-similarity', 'name', 'id')
    else:
        qs = qs.order_by('name', 'id')

    if filters.get('type'):
        qs = qs.filter(type__in=filters['type'])
    for field in ('places', 'altitude'):
        if filters.get(f'{field}_min') is not None:
            qs = qs.filter(**{f'{field}__gte': filters[f'{field}_min']})
        if filters.get(f'{field}_max') is not None:
            qs = qs.filter(**{f'{field}__lte': filters[f'{field}_max']})
    if filters.get('condition'):
        qs = qs.alias(condition_rounded=Func(F('condition'), function='core.round_half_even',
                                             output_field=IntegerField()))
        qs = qs.filter(condition_rounded__in=filters['condition'])
    return qs


def search_refuges(filters: dict, viewer_uid: Optional[str] = None, authenticated: bool = False,
                   is_admin: bool = False) -> list:
    qs = search_queryset(filters)
    if authenticated:
        covers = cover_photos(RefugeMedia.objects.filter(media_visible_to(viewer_uid, is_admin)))
        qs = qs.prefetch_related(Prefetch('media', queryset=covers, to_attr='media_list'))
    return list(qs)


def media_of(refuge: Refuge) -> Iterable[RefugeMedia]:
    return getattr(refuge, 'media_list', [])
