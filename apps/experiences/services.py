"""
Escriptures d'`experiences` (substitueixen l'`ExperienceController` de Firestore; docs/design/postgres-schema.md §2.9,
§2.15).

Excepcions de domini (cap tupla). La **propietat es comprova aquí** (només el creador o un admin editen i esborren) a
més de la RLS, que ho reforça a la BD. La mitjana de condició del refugi la manté el *trigger* `SECURITY DEFINER` de la
migració (mai es calcula aquí): `INSERT` vota, un `UPDATE` de `condition` ajusta el vot, i esborrar no toca res. Els
mitjans d'una experiència cauen per la FK `ON DELETE CASCADE`; els seus fitxers d'R2 s'esborren dins la mateixa
transacció (si R2 falla es desfà l'esborrat, com `apps.refuges.services.delete_media`).
"""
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


# `None` és un valor vàlid de `visited_on` (esborra la data): «no tocar» necessita un valor propi.
UNCHANGED = object()


class RefugeNotFound(Exception):
    """El refugi no existeix (inclou un ID que no és UUID)."""


class ExperienceNotFound(Exception):
    """L'experiència no existeix (inclou un ID que no és UUID)."""


class NotOwner(Exception):
    """Qui ho demana no és el creador ni admin."""


class MediaStorageError(Exception):
    """R2 no ha pogut esborrar un fitxer de l'experiència: es desfà l'esborrat de les files."""


# FK diferides que es comproven en inserir (`fk_checked_now`): si el refugi ha desaparegut, 404; la del creador es
# propaga (500 amb `error_id`).
_FK_CHECKS = {
    'activity.experiences_refuge_id_fk': lambda: RefugeNotFound('Refuge not found'),
    'activity.experiences_creator_uid_fk': None,
}


def create_experience(*, refuge_id, creator_uid: str, comment: str, condition: int,
                      visited_on: Optional[date] = None) -> Experience:
    """Crea l'experiència (existència del refugi + `INSERT … RETURNING`); el *trigger* vota a la mitjana del refugi."""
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
    """
    Edita el comentari, la condició (`None` = no tocar; `0` és un valor vàlid) i/o `visited_on` (`None` = esborrar la
    data). Sempre actualitza `modified_at` (rellotge de la BD). Si canvia la condició, el *trigger* ajusta la mitjana
    del refugi.
    """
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
    if not Experience.objects.filter(pk=experience.pk).update(**changes):       # esborrada alhora
        raise ExperienceNotFound('Experience not found')
    experience.refresh_from_db(fields=list(changes))
    return experience


def delete_experience(*, experience_id, actor_uid: Optional[str], is_admin: bool = False,
                      media_service=None) -> None:
    """
    Esborra l'experiència (un sol `DELETE`: la BD cascadeja els mitjans i els intents de pujada) i els fitxers d'R2 dels
    seus mitjans (clau i miniatura), també els pujats per un altre (un admin), i els de `quarantine/` dels intents
    (sense la fila, `purge_upload_intents` ja no els trobaria). No toca la mitjana del refugi.

    Les claus es llegeixen amb `system_context()`: un mitjà amagat d'un altre no és visible per al creador, però
    la cascada també l'esborra i el fitxer no pot quedar orfe (RGPD). Si R2 no esborra algun fitxer principal
    (`delete_files` informa de `failed` o llança), es desfà l'esborrat (`MediaStorageError`); una miniatura o un fitxer
    de `quarantine/` que falla només queda al log. Cada mitjà esborrat deixa una entrada `media.delete` a l'auditoria.
    """
    experience = selectors.get_experience(experience_id)
    if experience is None:
        raise ExperienceNotFound('Experience not found')
    _check_owner(experience, actor_uid, is_admin)

    with transaction.atomic():
        # Es bloqueja l'experiència abans de llegir les claus: una confirmació concurrent insereix un mitjà amb una FK
        # cap a aquesta fila (necessita `KEY SHARE`), de manera que no pot colar-s'hi un mitjà que la cascada esborri
        # sense que se n'esborri el fitxer d'R2 (orfe amb dades personals).
        if Experience.objects.select_for_update().filter(pk=experience.pk).first() is None:
            raise ExperienceNotFound('Experience not found')
        with system_context():
            rows = list(RefugeMedia.objects.filter(experience_id=experience.pk).values_list('key', 'thumb_key'))
            # Menys el d'un intent bloquejat per moderació: si no se'n va poder desar l'evidència, és l'única còpia
            leftovers = list(UploadIntent.objects.filter(experience_id=experience.pk)
                             .exclude(failure_reason=UploadFailureReason.MODERATION_BLOCKED)
                             .values_list('quarantine_key', flat=True))
        keys = [key for key, _ in rows]
        leftovers += [thumb for _, thumb in rows if thumb]
        if not Experience.objects.filter(pk=experience.pk).delete()[0]:          # esborrada alhora
            raise ExperienceNotFound('Experience not found')
        if keys or leftovers:
            service = media_service or r2_media_service.get_refugi_media_service()
        if keys:
            try:
                result = service.delete_files(keys)
            except Exception as exc:
                raise MediaStorageError('R2 ha fallat en esborrar els fitxers') from exc   # desfà l'esborrat
            if result.get('failed'):
                raise MediaStorageError('R2 no ha esborrat tots els fitxers')              # desfà l'esborrat

    if leftovers:
        service.delete_best_effort(leftovers, "miniatures i quarantine/ d'una experiència")

    for key in keys:                # com `apps.refuges.services.delete_media`: una entrada per mitjà
        audit.audit_log_service.log(actor_uid, audit.ACTION_MEDIA_DELETE, 'media', key,
                                    {'refuge_id': str(experience.refuge_id)})
