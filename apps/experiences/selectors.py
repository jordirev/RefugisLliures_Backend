from typing import List, Optional

from django.db.models import Prefetch

from apps.core.ids import parse_uuid
from apps.refuges.models import RefugeMedia
from apps.refuges.selectors import ordered_media

from .models import Experience


def get_experience(experience_id) -> Optional[Experience]:
    pk = parse_uuid(experience_id)
    return None if pk is None else Experience.objects.filter(pk=pk).first()


def get_experience_media(experience_id, viewer_uid: Optional[str] = None, is_admin: bool = False) -> List[RefugeMedia]:
    return list(ordered_media(viewer_uid, is_admin).filter(experience_id=experience_id))


def list_experiences(refuge_id, viewer_uid: Optional[str] = None, is_admin: bool = False) -> List[Experience]:
    pk = parse_uuid(refuge_id)
    if pk is None:
        return []
    media = Prefetch('media', queryset=ordered_media(viewer_uid, is_admin), to_attr='media_list')
    return list(Experience.objects.filter(refuge_id=pk).order_by('-modified_at', '-id').prefetch_related(media))
