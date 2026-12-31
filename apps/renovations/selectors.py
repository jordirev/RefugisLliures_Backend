from typing import Optional

from django.contrib.postgres.expressions import ArraySubquery
from django.db.models import F, OuterRef, Q

from apps.core.ids import parse_uuid
from apps.core.timezone_utils import get_madrid_today
from apps.refuges import selectors as refuge_selectors

from .models import Renovation, RenovationParticipant


def annotated():
    participants = ArraySubquery(
        RenovationParticipant.objects.filter(renovation_id=OuterRef('pk')).order_by('created_at', 'user_id')
        .values('user_id'))
    return Renovation.objects.annotate(participants_uids=participants, group_link=F('group_link_row__group_link'))


def is_ended() -> Q:
    return Q(finished_at__isnull=False) | Q(fin_date__lt=get_madrid_today())


def is_current() -> Q:
    return Q(finished_at__isnull=True, fin_date__gte=get_madrid_today())


def get_renovation(renovation_id) -> Optional[Renovation]:
    pk = parse_uuid(renovation_id)
    return annotated().filter(pk=pk).first() if pk else None


def list_active_renovations() -> list:
    return list(annotated().filter(is_current()).order_by('ini_date', 'id'))


def list_finished_renovations(uid: str) -> list:
    joined = RenovationParticipant.objects.filter(user_id=uid).values_list('renovation_id', flat=True)
    organised = Renovation.objects.filter(creator_id=uid).values_list('pk', flat=True)
    return list(annotated().filter(is_ended(), pk__in=joined.union(organised))
                .order_by('-fin_date', '-id'))


def list_refuge_renovations(refuge_id, active_only: bool = False) -> Optional[list]:
    pk = parse_uuid(refuge_id)
    if pk is None or not refuge_selectors.refuge_exists(pk):
        return None
    qs = annotated().filter(refuge_id=pk)
    if active_only:
        qs = qs.filter(is_current())
    return list(qs.order_by('ini_date', 'id'))


def find_overlapping(refuge_id, ini_date, fin_date, exclude_id=None) -> Optional[Renovation]:
    qs = annotated().filter(refuge_id=refuge_id, ini_date__lte=fin_date, fin_date__gte=ini_date)
    if exclude_id is not None:
        qs = qs.exclude(pk=exclude_id)
    return qs.order_by('ini_date', 'id').first()


RENOVATED_REFUGES_SQL = (
    '((SELECT count(*) FROM activity.renovations WHERE creator_uid = %s) '
    '+ (SELECT count(*) FROM activity.renovation_participants WHERE user_uid = %s))')
