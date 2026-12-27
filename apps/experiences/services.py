from datetime import date
from typing import Optional

from django.db import transaction

from apps.audit import services as audit
from apps.uploads.media import r2_media_service
from apps.uploads.models import UploadFailureReason, UploadIntent
from apps.core.db_errors import fk_checked_now
from apps.core.db_functions import TransactionNow
from apps.core.ids import parse_uuid
from apps.core.rls import system_context
from apps.refuges import selectors as refuge_selectors
from apps.refuges.models import RefugeMedia

from . import selectors
from .models import Experience


UNCHANGED = object()


class RefugeNotFound(Exception):
    pass


class ExperienceNotFound(Exception):
    pass


class NotOwner(Exception):
    pass


class MediaStorageError(Exception):
    pass


_FK_CHECKS = {
    'activity.experiences_refuge_id_fk': lambda: RefugeNotFound('Refuge not found'),
    'activity.experiences_creator_uid_fk': None,
}


def create_experience(*, refuge_id, creator_uid: str, comment: str, condition: int,
                      visited_on: Optional[date] = None) -> Experience:
    pk = parse_uuid(refuge_id)
    if pk is None or not refuge_selectors.refuge_exists(pk):
        raise RefugeNotFound('Refuge not found')
    with fk_checked_now(_FK_CHECKS):
        return Experience.objects.create(refuge_id=pk, creator_id=creator_uid, comment=comment, condition=condition,
                                         visited_on=visited_on)


def _check_owner(experience: Experience, actor_uid: Optional[str], is_admin: bool) -> None:
    if not is_admin and (not actor_uid or experience.creator_id != actor_uid):
        raise NotOwner('No ets el creador')


def update_experience(*, experience_id, actor_uid: Optional[str], is_admin: bool = False,
                      comment: Optional[str] = None, condition: Optional[int] = None,
                      visited_on=UNCHANGED) -> Experience:
    experience = selectors.get_experience(experience_id)
    if experience is None:
        raise ExperienceNotFound('Experience not found')
    _check_owner(experience, actor_uid, is_admin)
    changes = {'modified_at': TransactionNow()}
    if comment is not None:
        changes['comment'] = comment
    if condition is not None:
        changes['condition'] = condition
    if visited_on is not UNCHANGED:
        changes['visited_on'] = visited_on
    if not Experience.objects.filter(pk=experience.pk).update(**changes):
        raise ExperienceNotFound('Experience not found')
    experience.refresh_from_db(fields=list(changes))
    return experience


def delete_experience(*, experience_id, actor_uid: Optional[str], is_admin: bool = False,
                      media_service=None) -> None:
    experience = selectors.get_experience(experience_id)
    if experience is None:
        raise ExperienceNotFound('Experience not found')
    _check_owner(experience, actor_uid, is_admin)

    with transaction.atomic():
        if Experience.objects.select_for_update().filter(pk=experience.pk).first() is None:
            raise ExperienceNotFound('Experience not found')
        with system_context():
            rows = list(RefugeMedia.objects.filter(experience_id=experience.pk).values_list('key', 'thumb_key'))
            leftovers = list(UploadIntent.objects.filter(experience_id=experience.pk)
                             .exclude(failure_reason=UploadFailureReason.MODERATION_BLOCKED)
                             .values_list('quarantine_key', flat=True))
        keys = [key for key, _ in rows]
        leftovers += [thumb for _, thumb in rows if thumb]
        if not Experience.objects.filter(pk=experience.pk).delete()[0]:
            raise ExperienceNotFound('Experience not found')
        if keys or leftovers:
            service = media_service or r2_media_service.get_refugi_media_service()
        if keys:
            try:
                result = service.delete_files(keys)
            except Exception as exc:
                raise MediaStorageError('R2 ha fallat en esborrar els fitxers') from exc
            if result.get('failed'):
                raise MediaStorageError('R2 no ha esborrat tots els fitxers')

    if leftovers:
        service.delete_best_effort(leftovers, "miniatures i quarantine/ d'una experiència")

    for key in keys:
        audit.audit_log_service.log(actor_uid, audit.ACTION_MEDIA_DELETE, 'media', key,
                                    {'refuge_id': str(experience.refuge_id)})
