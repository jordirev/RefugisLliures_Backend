"""
Escriptures de `moderation` (docs/design/postgres-schema.md §2.20–§2.22, §8.3; D40, D41): denunciar, resoldre i purgar.

- **Denunciar** (`create_report`): un únic bloc `system_context()` acotat (la RLS només deixa veure les denúncies pròpies,
  però cal comptar denunciants diferents, ocultar el mitjà i avisar-ne l'autor). El mitjà es llegeix amb `FOR UPDATE`:
  serialitza el recompte i l'ocultació (tres denunciants alhora = un sol avís). El 409 és la restricció `UNIQUE`
  (`media_reports_unique_reporter_uq`), traduïda per `constraint_name`.
- **Resoldre** (`resolve_report`): una transacció (`atomic`) que resol totes les denúncies pendents del mateix mitjà amb una
  sola decisió, un avís per decisió i un sol *strike*. Es bloquegen el mitjà i després les seves denúncies pendents per
  `id`, el mateix ordre que en denunciar (cap interbloqueig). CSAM: primer es **copien** tots els fitxers a
  `moderation-hold/`, després s'esborren la fila i els originals; si R2 falla, tot es desfà (l'evidència no es pot perdre).
- **Textos** (`create_text_report`, `resolve_text_report`): experiències, dubtes i respostes, amb les mateixes
  decisions, *strikes* i avisos. No tenen estat: una denúncia no els oculta mai, i retirar-los és esborrar-los (la
  denúncia en conserva el text).
- **Purgar** (`purge_expired`): retenció de §8.3 (denúncies i avisos 24 mesos després de resoldre; `legal_hold` 5 anys).
"""
import logging
import uuid
from typing import Any, Dict, List, Optional, Tuple

from django.db import IntegrityError, connection, transaction
from django.db.models import Count
from django.db.models.functions import Now

from apps.uploads.media import r2_media_service
from apps.accounts import services as account_services
from apps.audit import services as audit
from apps.core.db_errors import constraint_name, fk_checked_now
from apps.core.ids import parse_uuid
from apps.core.purge import purge_in_batches
from apps.core.rls import system_context
from apps.core.timezone_utils import isoformat_madrid
from apps.doubts.models import Answer, Doubt
from apps.experiences import services as experience_services
from apps.experiences.models import Experience
from apps.notifications.messages import Event
from apps.notifications.services import notify
from apps.refuges import selectors as refuge_selectors
from apps.refuges.models import MediaStatus, RefugeMedia

from . import selectors
from .models import (
    AUTO_HIDE_DISTINCT_REPORTERS, AUTO_HIDE_REASONS, CSAM_REASON, TEXT_TYPES, ContentType, MediaReport,
    ModerationNotice, NoticeAction, NoticeType, ReportAction, ReportPriority, ReportSource, ReportStatus)
from .serializers import report_to_dict, text_report_to_dict

logger = logging.getLogger(__name__)

STRIKES_TO_BLOCK = 3
UNIQUE_REPORTER_CONSTRAINT = 'media_reports_unique_reporter_uq'
UNIQUE_TEXT_CONSTRAINT = 'media_reports_unique_text_uq'
HOLD_PREFIX = r2_media_service.MODERATION_HOLD_PREFIX + '/'

HIDDEN_NOTICE_STATEMENT = ("El teu contingut s'ha ocultat de manera cautelar perquè ha rebut una denúncia que "
                           "requereix revisió. Un moderador el revisarà.")

# Retenció (§8.3): mesos naturals aproximats en dies, com els 24 mesos de la decisió 9; `legal_hold`, com l'auditoria.
RETENTION_DAYS = 730


class RefugeNotFound(Exception):
    """El refugi no existeix (o l'ID no és un UUID)."""


class MediaNotFound(Exception):
    """El mitjà no existeix en aquest refugi, està retirat o és evidència retinguda."""


class OwnMedia(Exception):
    """L'autor no pot denunciar el seu propi mitjà."""


class TextNotFound(Exception):
    """L'experiència, el dubte o la resposta no existeix."""


class OwnText(Exception):
    """L'autor no pot denunciar el seu propi text."""


class AlreadyReported(Exception):
    """El denunciant ja havia denunciat aquest contingut."""


class MediaReviewPending(Exception):
    """Una foto de l'experiència té una denúncia CSAM pendent: s'ha de resoldre abans d'esborrar l'experiència."""


class ReportNotFound(Exception):
    """La denúncia no existeix (o l'ID no és un UUID)."""


class AlreadyResolved(Exception):
    """La denúncia ja està resolta."""


class EvidenceHoldError(Exception):
    """No s'ha pogut copiar l'evidència a `moderation-hold/` (R2): la resolució es desfà."""


def _opt_str(value) -> Optional[str]:
    return str(value) if value else None


# =============================================================================
# Denúncia
# =============================================================================

def _insert_report(*, reason: str, **fields) -> MediaReport:
    """Desa la denúncia amb la prioritat del motiu; `AlreadyReported` si el denunciant ja la tenia."""
    try:
        with transaction.atomic():
            return MediaReport.objects.create(
                reason=reason, legal_hold=(reason == CSAM_REASON),
                priority=ReportPriority.HIGH if reason in AUTO_HIDE_REASONS else ReportPriority.NORMAL, **fields)
    except IntegrityError as exc:
        if constraint_name(exc) in (UNIQUE_REPORTER_CONSTRAINT, UNIQUE_TEXT_CONSTRAINT):
            raise AlreadyReported() from None
        raise


def create_report(*, reporter_uid: str, refuge_id, media_key: str, reason: str,
                  details: Optional[str] = None) -> Dict[str, Any]:
    """
    Crea la denúncia i, si toca, oculta el mitjà i en avisa l'autor. Retorna el diccionari de la resposta de l'API.

    Raises: `RefugeNotFound`, `MediaNotFound`, `OwnMedia`, `AlreadyReported`.
    """
    refuge_pk = parse_uuid(refuge_id)
    if refuge_pk is None or not refuge_selectors.refuge_exists(refuge_pk):
        raise RefugeNotFound()
    if media_key.startswith(HOLD_PREFIX):            # evidència retinguda: no és pública
        raise MediaNotFound()
    details = (details or '').strip() or None

    with system_context():
        # `FOR UPDATE`: serialitza el recompte de denunciants i l'ocultació d'aquest mitjà (concurrència).
        found = list(RefugeMedia.objects.select_for_update()
                     .filter(key=media_key, refuge_id=refuge_pk).values_list('creator_id', 'status')[:1])
        if not found or found[0][1] == MediaStatus.REMOVED:
            raise MediaNotFound()
        creator_uid, media_status = found[0]
        if creator_uid == reporter_uid:
            raise OwnMedia()
        report = _insert_report(refuge_id=refuge_pk, media_key=media_key, reporter_id=reporter_uid, reason=reason,
                                details=details, media_creator_id=creator_uid)

        should_hide = reason in AUTO_HIDE_REASONS
        if not should_hide:
            distinct = (MediaReport.objects
                        .filter(refuge_id=refuge_pk, media_key=media_key, status=ReportStatus.PENDING,
                                reporter__isnull=False)
                        .aggregate(n=Count('reporter_id', distinct=True))['n'])
            should_hide = distinct >= AUTO_HIDE_DISTINCT_REPORTERS
        hidden = False
        if should_hide and media_status == MediaStatus.VISIBLE:
            hidden = bool(RefugeMedia.objects.filter(key=media_key, refuge_id=refuge_pk, status=MediaStatus.VISIBLE)
                          .update(status=MediaStatus.HIDDEN_PENDING_REVIEW))
            if hidden and creator_uid:
                ModerationNotice.objects.create(
                    user_id=creator_uid, type=NoticeType.CONTENT_HIDDEN, statement=HIDDEN_NOTICE_STATEMENT,
                    refuge_id=refuge_pk, media_key=media_key, reason=reason, action=NoticeAction.AUTO_HIDE,
                    report_id=report.pk, automated=True)

    audit.audit_log_service.log(reporter_uid, audit.ACTION_REPORT_CREATE, 'media', media_key,
                                {'refuge_id': str(refuge_pk), 'reason': reason, 'report_id': str(report.pk)})
    if hidden:
        audit.audit_log_service.log('system', audit.ACTION_MODERATION_AUTO_HIDE, 'media', media_key,
                                    {'refuge_id': str(refuge_pk), 'trigger_reason': reason})
    return {
        'id': str(report.pk), 'refuge_id': str(refuge_pk), 'media_key': media_key, 'reason': reason,
        'details': details, 'status': report.status, 'priority': report.priority,
        'created_at': isoformat_madrid(report.created_at), 'media_hidden': hidden,
    }


# Si el refugi o l'autor s'esborren alhora, el text també ha desaparegut: 404.
_TEXT_FK_CHECKS = {
    'moderation.media_reports_refuge_id_fk': TextNotFound,
    'moderation.media_reports_media_creator_uid_fk': TextNotFound,
}


def _lock_text(content_type: str, content_id) -> None:
    """
    Serialitza denunciar i resoldre un mateix text fins al `COMMIT`: una denúncia en curs entra a la decisió o ja no
    troba el text. No es bloqueja la fila perquè `app` no té `UPDATE` sobre els dubtes ni les respostes.
    """
    with connection.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                    [f'text-report:{content_type}:{content_id}'])


def create_text_report(*, reporter_uid: str, content_type: str, content_id, reason: str,
                       details: Optional[str] = None) -> Dict[str, Any]:
    """
    Crea la denúncia d'un text (`content_type` de `TEXT_TYPES`) i en guarda una còpia. No l'oculta. Retorna el
    diccionari de la resposta de l'API. Si ja se n'ha resolt una del mateix denunciant, només se n'accepta una altra
    quan l'autor ha canviat el text.

    Raises: `TextNotFound`, `OwnText`, `AlreadyReported`.
    """
    text_pk = parse_uuid(content_id)
    if text_pk is None:
        raise TextNotFound()
    _lock_text(content_type, text_pk)
    text = selectors.get_text(content_type, text_pk)
    if text is None:
        raise TextNotFound()
    if text.creator_uid == reporter_uid:
        raise OwnText()
    if MediaReport.objects.filter(content_type=content_type, content_id=text.id, reporter_id=reporter_uid,
                                  content_text=text.text).exists():
        raise AlreadyReported()
    with fk_checked_now(_TEXT_FK_CHECKS):
        report = _insert_report(
            content_type=content_type, content_id=text.id, content_text=text.text, refuge_id=text.refuge_id,
            media_creator_id=text.creator_uid, reporter_id=reporter_uid, reason=reason,
            details=(details or '').strip() or None)
    audit.audit_log_service.log(reporter_uid, audit.ACTION_TEXT_REPORT_CREATE, content_type, str(text.id),
                                {'refuge_id': str(text.refuge_id), 'reason': reason, 'report_id': str(report.pk)})
    return {
        'id': str(report.pk), 'content_type': content_type, 'content_id': str(text.id),
        'refuge_id': str(text.refuge_id), 'reason': reason, 'details': report.details, 'status': report.status,
        'priority': report.priority, 'created_at': isoformat_madrid(report.created_at),
    }


# =============================================================================
# Resolució
# =============================================================================

def _notify(creator_uid: Optional[str], notice_type: str, statement: str, report: MediaReport, action: str,
            strikes: Optional[int] = None) -> None:
    """Un avís de decisió per a l'autor del contingut (cap si l'autor ja no existeix)."""
    if not creator_uid:
        return
    ModerationNotice.objects.create(
        user_id=creator_uid, type=notice_type, statement=statement, refuge_id=report.refuge_id,
        content_type=report.content_type, content_id=report.content_id, media_key=report.media_key,
        reason=report.reason, action=action, report_id=report.pk, automated=False, strikes=strikes)


def _lock_related(report: MediaReport) -> Tuple[MediaReport, List[MediaReport]]:
    """
    Bloqueja les denúncies pendents del mateix contingut, per `id` (ordre determinista). Retorna `report` rellegida
    (l'autor pot haver esborrat el compte mentrestant) i totes. `AlreadyResolved` si ja l'ha resolta un altre admin.
    """
    same = ({'media_key': report.media_key, 'refuge_id': report.refuge_id}
            if report.content_type == ContentType.MEDIA
            else {'content_type': report.content_type, 'content_id': report.content_id})
    related = list(MediaReport.objects.select_for_update().filter(status=ReportStatus.PENDING, **same).order_by('id'))
    fresh = next((r for r in related if r.pk == report.pk), None)
    if fresh is None:
        raise AlreadyResolved()
    return fresh, related


def _open_report(report_id, content_types) -> MediaReport:
    """La denúncia pendent. Raises: `ReportNotFound` (també si és d'un altre tipus de contingut), `AlreadyResolved`."""
    pk = parse_uuid(report_id)
    report = MediaReport.objects.filter(pk=pk, content_type__in=content_types).first() if pk else None
    if report is None:
        raise ReportNotFound()
    if report.status == ReportStatus.RESOLVED:
        raise AlreadyResolved()
    return report


def _sanction(report: MediaReport, *, action: str, statement: str, is_csam: bool,
              admin_uid: str) -> Tuple[Optional[int], bool]:
    """
    Conseqüències d'una retirada per a l'autor: l'*strike*, l'avís i, si toca, el bloqueig. Retorna
    `(strikes, user_blocked)`; no fa res si l'autor ja no existeix.
    """
    creator_uid = report.media_creator_id
    if not creator_uid:
        return None, False
    strikes = None
    if action == ReportAction.REMOVE_AND_STRIKE:
        strikes = account_services.increment_moderation_strikes(creator_uid)
    _notify(creator_uid, NoticeType.STRIKE if action == ReportAction.REMOVE_AND_STRIKE
            else NoticeType.CONTENT_REMOVED, statement, report, action, strikes=strikes)
    notify(Event.CONTENT_REMOVED, [creator_uid], 'avisos')
    if not is_csam and (strikes is None or strikes < STRIKES_TO_BLOCK):
        return strikes, False
    block_reason = 'csam_confirmed' if is_csam else 'strikes'
    if account_services.set_blocked(creator_uid, True, reason=block_reason):
        _notify(creator_uid, NoticeType.ACCOUNT_BLOCKED,
                "El compte s'ha bloquejat: " + ("contingut d'abús sexual infantil confirmat." if is_csam
                                                else f"s'han acumulat {strikes} infraccions."),
                report, action, strikes=strikes)
        audit.audit_log_service.log(admin_uid, audit.ACTION_USER_BLOCKED, 'user', creator_uid,
                                    {'reason': block_reason, 'report_id': str(report.pk)})
    return strikes, True


def _close_reports(report: MediaReport, related: List[MediaReport], *, action: str, statement: str, is_csam: bool,
                   admin_uid: str, removed_text: Optional[str] = None) -> MediaReport:
    """Tanca totes les denúncies `related` amb la mateixa decisió, ho audita i retorna `report` rellegida."""
    changes = dict(status=ReportStatus.RESOLVED, resolved_at=Now(), resolved_by_id=admin_uid, action=action,
                   statement=statement)
    if action != ReportAction.DISMISS:
        changes['removed_text'] = removed_text
        if is_csam:                                     # descartada: les germanes corrents no es retenen 5 anys
            changes['legal_hold'] = True
    elif report.content_type != ContentType.MEDIA and not report.media_creator_id:
        changes['content_text'] = ''                    # l'autor ha esborrat el compte: com fa el *trigger*
    MediaReport.objects.filter(pk__in=[r.pk for r in related]).update(**changes)
    audit.audit_log_service.log(admin_uid, audit.ACTION_MODERATION_RESOLVE, report.content_type,
                                report.media_key or str(report.content_id),
                                {'refuge_id': _opt_str(report.refuge_id), 'action': action,
                                 'report_ids': [str(r.pk) for r in related], 'csam': is_csam})
    return MediaReport.objects.get(pk=report.pk)


def _hold_media(media_key: str, thumb_key: Optional[str]) -> List[str]:
    """
    Retenció CSAM: copia el fitxer i la miniatura a `moderation-hold/`. Retorna les claus originals, que s'esborren d'R2
    (`_delete_originals`) a l'ÚLTIM pas de la transacció: si la BD falla després, els originals encara hi són.
    Si una còpia falla, `EvidenceHoldError`, tret que ja hi sigui d'un intent anterior que es va desfer després
    d'esborrar l'original (les claus són úniques i els fitxers no canvien mai).
    """
    keys = [k for k in (media_key, thumb_key) if k]
    service = r2_media_service.get_refugi_media_service()
    for key in keys:
        hold_key = r2_media_service.moderation_hold_key(key)
        if service.copy_object(key, hold_key):
            continue
        try:
            held = service.head_object(hold_key)
        except r2_media_service.R2_ERRORS as exc:
            raise EvidenceHoldError() from exc
        if held is None:
            raise EvidenceHoldError()
    return keys


def _delete_originals(keys: List[str]) -> None:
    service = r2_media_service.get_refugi_media_service()
    for key in keys:
        if not service.delete_file(key):
            logger.warning("Evidència copiada a moderation-hold/ però no s'ha pogut esborrar l'original %s", key)


def resolve_report(*, report_id, action: str, statement: str, admin_uid: str) -> Dict[str, Any]:
    """
    Resol la denúncia i TOTES les pendents del mateix mitjà (una decisió per mitjà). Es fa dins d'una transacció pròpia:
    qualsevol error la desfà sencera.

    - dismiss: el mitjà ocult torna a ser visible (avís `content_restored`); si no estava ocult, no canvia res.
    - remove: `removed` (es conserva per a recursos; només el veuen l'autor i els admins) · remove_and_strike: + 1 strike;
      a 3, bloqueig `strikes` (si l'usuari ja estava bloquejat, el motiu es conserva i no es torna a avisar).
    - CSAM (alguna denúncia del mitjà amb `child_sexual_abuse`) amb remove/remove_and_strike: el fitxer passa a
      `moderation-hold/`, la fila s'esborra, l'usuari es bloqueja (`csam_confirmed`) i les denúncies passen a `legal_hold`.

    Raises: `ReportNotFound`, `AlreadyResolved`, `EvidenceHoldError`.
    """
    report = _open_report(report_id, [ContentType.MEDIA])

    with transaction.atomic():
        # Primer el mitjà: una denúncia en curs acaba (i es resol amb les altres) o espera (i el troba resolt).
        media_row = RefugeMedia.objects.filter(key=report.media_key, refuge_id=report.refuge_id)
        media = media_row.select_for_update().values('thumb_key').first()
        report, related = _lock_related(report)
        is_csam = any(r.reason == CSAM_REASON for r in related)
        media_status = None
        held_keys: List[str] = []
        strikes, user_blocked = None, False

        if action == ReportAction.DISMISS:
            if media_row.filter(status=MediaStatus.HIDDEN_PENDING_REVIEW).update(status=MediaStatus.VISIBLE):
                media_status = MediaStatus.VISIBLE.value
                _notify(report.media_creator_id, NoticeType.CONTENT_RESTORED, statement, report, action)
        else:
            if media is not None:
                if is_csam:
                    held_keys = _hold_media(report.media_key, media['thumb_key'])
                    media_row.delete()
                    media_status = 'held'
                else:
                    media_row.update(status=MediaStatus.REMOVED)
                    media_status = MediaStatus.REMOVED.value
            strikes, user_blocked = _sanction(report, action=action, statement=statement, is_csam=is_csam,
                                              admin_uid=admin_uid)
        resolved = _close_reports(report, related, action=action, statement=statement, is_csam=is_csam,
                                  admin_uid=admin_uid)
        if held_keys:
            _delete_originals(held_keys)

    return {
        'report': report_to_dict(resolved),
        'resolved_report_ids': [str(r.pk) for r in related],
        'media_status': media_status,
        'strikes': strikes,
        'user_blocked': user_blocked,
    }


def _lock_photos(report: MediaReport) -> List[Tuple[str, Optional[str]]]:
    """
    Bloqueja l'experiència i les seves fotos, i en retorna `(key, thumb_key)`. Va abans que les denúncies i l'usuari,
    el mateix ordre que `resolve_report` (cap interbloqueig), i fins al `COMMIT` no s'hi pot afegir ni denunciar cap
    foto: la que caigués amb l'experiència sense còpia seria evidència perduda.
    """
    if report.content_type != ContentType.EXPERIENCE:
        return []
    list(Experience.objects.select_for_update().filter(pk=report.content_id).values_list('pk'))
    return list(RefugeMedia.objects.select_for_update().filter(experience_id=report.content_id).order_by('key')
                .values_list('key', 'thumb_key'))


def _remove_text(report: MediaReport, *, admin_uid: str) -> bool:
    """
    Esborra el text denunciat; `False` si ja no existia. Amb un dubte o una resposta en cauen també les respostes, i amb
    una experiència, les fotos.
    """
    if report.content_type != ContentType.EXPERIENCE:
        model = Doubt if report.content_type == ContentType.DOUBT else Answer
        return bool(model.objects.filter(pk=report.content_id).delete()[0])
    try:
        experience_services.delete_experience(experience_id=report.content_id, actor_uid=admin_uid, is_admin=True)
    except experience_services.ExperienceNotFound:
        return False
    return True


def resolve_text_report(*, report_id, action: str, statement: str, admin_uid: str) -> Dict[str, Any]:
    """
    Com `resolve_report`, per a la denúncia d'un text i TOTES les pendents del mateix text. `dismiss` no canvia res ni
    avisa l'autor (el text no s'havia ocultat); `remove` i `remove_and_strike` l'esborren, i les denúncies en conserven
    la versió retirada (`removed_text`). Si alguna denúncia és `child_sexual_abuse`, l'usuari es bloqueja, les denúncies
    passen a `legal_hold` i les fotos de l'experiència es copien abans a `moderation-hold/`.

    Raises: `ReportNotFound`, `AlreadyResolved`, `MediaReviewPending`, `EvidenceHoldError`,
    `experiences.services.MediaStorageError`.
    """
    report = _open_report(report_id, TEXT_TYPES)
    remove = action != ReportAction.DISMISS
    with transaction.atomic():
        _lock_text(report.content_type, report.content_id)
        photos = _lock_photos(report) if remove else []
        report, related = _lock_related(report)
        is_csam = any(r.reason == CSAM_REASON for r in related)
        # Sense la foto, qui l'ha de revisar ja no la podria veure.
        if photos and MediaReport.objects.filter(reason=CSAM_REASON, status=ReportStatus.PENDING,
                                                 media_key__in=[key for key, _ in photos]).exists():
            raise MediaReviewPending()
        text = selectors.get_text(report.content_type, report.content_id) if remove else None
        removed, strikes, user_blocked = False, None, False
        if remove:
            strikes, user_blocked = _sanction(report, action=action, statement=statement, is_csam=is_csam,
                                              admin_uid=admin_uid)
        resolved = _close_reports(report, related, action=action, statement=statement, is_csam=is_csam,
                                  admin_uid=admin_uid, removed_text=text.text if text else None)
        if remove:                                      # l'últim: esborra fitxers d'R2, que no es poden desfer
            if is_csam:
                for key, thumb_key in photos:
                    _hold_media(key, thumb_key)
            removed = _remove_text(report, admin_uid=admin_uid)
    return {
        'report': text_report_to_dict(resolved),
        'resolved_report_ids': [str(r.pk) for r in related],
        'content_removed': removed,
        'strikes': strikes,
        'user_blocked': user_blocked,
    }


# =============================================================================
# Pujada bloquejada per la llista de hashes
# =============================================================================

UPLOAD_BLOCKED_STATEMENT = ("Un fitxer que has intentat pujar coincideix amb una llista de contingut il·legal conegut. "
                            "No s'ha publicat i el compte s'ha bloquejat.")


def register_upload_block(*, uid: str, refuge_id, hold_key: str, upload_id: str, provider: str, match_type: str,
                          category: str) -> uuid.UUID:
    """
    Registra una pujada bloquejada per coincidència de hash: denúncia automàtica `child_sexual_abuse` (alta prioritat,
    `legal_hold`, `reporter_uid` NULL; `refuge_id` NULL per a un avatar), avís `account_blocked`/`upload_blocked` lligat
    a la denúncia i auditoria `legal_hold` (`hash_block` i `user_blocked`, actor sistema, sense l'UID a les metadades).
    El bloqueig de l'usuari i el moviment de l'evidència els fa qui crida. Retorna l'`id` de la denúncia.
    """
    refuge_pk = parse_uuid(refuge_id) if refuge_id else None
    with system_context():            # escriptura creuada: denúncia automàtica i avís per a un altre usuari (§2.20)
        report = MediaReport.objects.create(
            refuge_id=refuge_pk, media_key=hold_key, reason=CSAM_REASON, priority=ReportPriority.HIGH,
            source=ReportSource.AUTOMATIC, legal_hold=True, media_creator_id=uid,
            details=f'Coincidència automàtica ({provider}/{match_type}, categoria {category})')
        ModerationNotice.objects.create(
            user_id=uid, type=NoticeType.ACCOUNT_BLOCKED, statement=UPLOAD_BLOCKED_STATEMENT, refuge_id=refuge_pk,
            reason=CSAM_REASON, action=NoticeAction.UPLOAD_BLOCKED, report_id=report.pk, automated=True)
    audit.audit_log_service.log('system', audit.ACTION_MODERATION_HASH_BLOCK, 'upload', upload_id,
                                {'provider': provider, 'match_type': match_type, 'upload_id': upload_id})
    audit.audit_log_service.log('system', audit.ACTION_USER_BLOCKED, 'user', uid,
                                {'reason': 'moderation_hash_match'})
    return report.pk


# =============================================================================
# Purga (job; retenció §8.3)
# =============================================================================

# Denúncies caducades: no `legal_hold` 24 mesos després de resoldre's (les pendents no caduquen); `legal_hold` 5 anys
# després de resoldre's o, si no, de crear-se. (La data base és sempre «ara» de la BD: res al SQL depèn del dia.)
_SELECT_REPORTS_SQL = """
SELECT id FROM moderation.media_reports
 WHERE (NOT legal_hold AND status = 'resolved' AND resolved_at < now() - make_interval(days => %s))
    OR (legal_hold AND coalesce(resolved_at, created_at) < now() - make_interval(days => %s))
 ORDER BY id LIMIT %s"""
# Avisos: 24 mesos, tret dels lligats a una denúncia `legal_hold` encara vigent (cauen amb ella als 5 anys).
_SELECT_NOTICES_SQL = """
SELECT n.id FROM moderation.moderation_notices n
 WHERE (n.created_at < now() - make_interval(days => %s) AND NOT EXISTS (
            SELECT 1 FROM moderation.media_reports r WHERE r.id = n.report_id AND r.legal_hold))
    OR EXISTS (SELECT 1 FROM moderation.media_reports r
                WHERE r.id = n.report_id AND r.legal_hold
                  AND coalesce(r.resolved_at, r.created_at) < now() - make_interval(days => %s))
 ORDER BY n.id LIMIT %s"""


def purge_expired(batch_size: int = 5000) -> Dict[str, int]:
    """
    Esborra denúncies i avisos caducats en lots de `batch_size`. Primer els avisos (cauen pel seu termini; els lligats a
    una denúncia `legal_hold` esperen que aquesta caduqui) i després les denúncies (els avisos que queden apuntant-hi
    passen a `report_id` NULL per la FK i cauen pel termini de 24 mesos).
    """
    days = [RETENTION_DAYS, audit.LEGAL_HOLD_RETENTION_DAYS]
    notices = purge_in_batches('moderation.moderation_notices', _SELECT_NOTICES_SQL, days, batch_size)
    reports = purge_in_batches('moderation.media_reports', _SELECT_REPORTS_SQL, days, batch_size)
    return {'reports': reports, 'notices': notices}
