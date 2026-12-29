from typing import Optional

from apps.core.ids import parse_uuid

from .models import RefugeProposal, Status


def list_proposals(*, status: Optional[str] = None, refuge_id=None, creator_uid: Optional[str] = None) -> list:
    queryset = RefugeProposal.objects.all()
    if not creator_uid:
        queryset = queryset.exclude(status=Status.TO_CHECK)
    if status:
        queryset = queryset.filter(status=status)
    if refuge_id is not None:
        pk = parse_uuid(refuge_id)
        if pk is None:
            return []
        queryset = queryset.filter(refuge_id=pk)
    if creator_uid:
        queryset = queryset.filter(creator_id=creator_uid)
    return list(queryset.order_by('-created_at', '-id'))
