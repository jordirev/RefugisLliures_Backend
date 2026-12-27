from typing import Optional

from django.db import transaction

from apps.audit import services as audit
from apps.uploads.media import r2_media_service

from . import selectors
from .models import RefugeMedia


class MediaNotFound(Exception):
    pass


class MediaForbidden(Exception):
    pass


class MediaStorageError(Exception):
    pass


def delete_media(*, refuge_id, key: str, actor_uid: Optional[str], is_admin: bool, media_service=None) -> None:
    media = selectors.get_media_by_key(refuge_id, key)
    if media is None:
        raise (MediaNotFound if is_admin else MediaForbidden)('Mitjà no trobat')
    if not is_admin and media.creator_id != actor_uid:
        raise MediaForbidden('Només l\'autor del mitjà o un administrador el poden eliminar')

    service = media_service or r2_media_service.get_refugi_media_service()
    with transaction.atomic():
        deleted, _ = RefugeMedia.objects.filter(pk=key).delete()
        if not deleted:
            raise MediaNotFound('Mitjà no trobat')
        try:
            stored = service.delete_file(key)
        except Exception as exc:
            raise MediaStorageError('R2 ha fallat en esborrar el fitxer') from exc
        if not stored:
            raise MediaStorageError('R2 no ha esborrat el fitxer')

    if media.thumb_key:
        service.delete_best_effort([media.thumb_key], 'miniatura')

    audit.audit_log_service.log(actor_uid, audit.ACTION_MEDIA_DELETE, 'media', key, {'refuge_id': str(refuge_id)})
