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

RETENTION_DAYS = 730
APPEAL_MONTHS = 6       # termini per reclamar una retirada (art. 20 DSA)


class RefugeNotFound(Exception):
    pass


class MediaNotFound(Exception):
    pass


class OwnMedia(Exception):
    pass


class TextNotFound(Exception):
    pass


class OwnText(Exception):
    pass


class AlreadyReported(Exception):
    pass


class MediaReviewPending(Exception):
    pass


class ReportNotFound(Exception):
    pass


class AlreadyResolved(Exception):
    pass


class EvidenceHoldError(Exception):
    pass


class MediaPurgeError(Exception):
    pass


def _opt_str(value) -> Optional[str]:
    return str(value) if value else None


def _insert_report(*, reason: str, **fields) -> MediaReport:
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
    refuge_pk = parse_uuid(refuge_id)
    if refuge_pk is None or not refuge_selectors.refuge_exists(refuge_pk):
        raise RefugeNotFound()
    if media_key.startswith(HOLD_PREFIX):
        raise MediaNotFound()
    details = (details or '').strip() or None

    with system_context():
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


_TEXT_FK_CHECKS = {
    'moderation.media_reports_refuge_id_fk': TextNotFound,
    'moderation.media_reports_media_creator_uid_fk': TextNotFound,
}


def _lock_text(content_type: str, content_id) -> None:
    with connection.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                    [f'text-report:{content_type}:{content_id}'])


def create_text_report(*, reporter_uid: str, content_type: str, content_id, reason: str,
                       details: Optional[str] = None) -> Dict[str, Any]:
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


def _notify(creator_uid: Optional[str], notice_type: str, statement: str, report: MediaReport, action: str,
            strikes: Optional[int] = None) -> None:
    if not creator_uid:
        return
    ModerationNotice.objects.create(
        user_id=creator_uid, type=notice_type, statement=statement, refuge_id=report.refuge_id,
        content_type=report.content_type, content_id=report.content_id, media_key=report.media_key,
        reason=report.reason, action=action, report_id=report.pk, automated=False, strikes=strikes)


def _lock_related(report: MediaReport) -> Tuple[MediaReport, List[MediaReport]]:
    same = ({'media_key': report.media_key, 'refuge_id': report.refuge_id}
            if report.content_type == ContentType.MEDIA
            else {'content_type': report.content_type, 'content_id': report.content_id})
    related = list(MediaReport.objects.select_for_update().filter(status=ReportStatus.PENDING, **same).order_by('id'))
    fresh = next((r for r in related if r.pk == report.pk), None)
    if fresh is None:
        raise AlreadyResolved()
    return fresh, related


def _open_report(report_id, content_types) -> MediaReport:
    pk = parse_uuid(report_id)
    report = MediaReport.objects.filter(pk=pk, content_type__in=content_types).first() if pk else None
    if report is None:
        raise ReportNotFound()
    if report.status == ReportStatus.RESOLVED:
        raise AlreadyResolved()
    return report


def _sanction(report: MediaReport, *, action: str, statement: str, is_csam: bool,
              admin_uid: str) -> Tuple[Optional[int], bool]:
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
    changes = dict(status=ReportStatus.RESOLVED, resolved_at=Now(), resolved_by_id=admin_uid, action=action,
                   statement=statement)
    if action != ReportAction.DISMISS:
        changes['removed_text'] = removed_text
        if is_csam:
            changes['legal_hold'] = True
    elif report.content_type != ContentType.MEDIA and not report.media_creator_id:
        changes['content_text'] = ''
    MediaReport.objects.filter(pk__in=[r.pk for r in related]).update(**changes)
    audit.audit_log_service.log(admin_uid, audit.ACTION_MODERATION_RESOLVE, report.content_type,
                                report.media_key or str(report.content_id),
                                {'refuge_id': _opt_str(report.refuge_id), 'action': action,
                                 'report_ids': [str(r.pk) for r in related], 'csam': is_csam})
    return MediaReport.objects.get(pk=report.pk)


def _hold_media(media_key: str, thumb_key: Optional[str]) -> List[str]:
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
    report = _open_report(report_id, [ContentType.MEDIA])

    with transaction.atomic():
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
    if report.content_type != ContentType.EXPERIENCE:
        return []
    list(Experience.objects.select_for_update().filter(pk=report.content_id).values_list('pk'))
    return list(RefugeMedia.objects.select_for_update().filter(experience_id=report.content_id).order_by('key')
                .values_list('key', 'thumb_key'))


def _remove_text(report: MediaReport, *, admin_uid: str) -> bool:
    if report.content_type != ContentType.EXPERIENCE:
        model = Doubt if report.content_type == ContentType.DOUBT else Answer
        return bool(model.objects.filter(pk=report.content_id).delete()[0])
    try:
        experience_services.delete_experience(experience_id=report.content_id, actor_uid=admin_uid, is_admin=True)
    except experience_services.ExperienceNotFound:
        return False
    return True


def resolve_text_report(*, report_id, action: str, statement: str, admin_uid: str) -> Dict[str, Any]:
    report = _open_report(report_id, TEXT_TYPES)
    remove = action != ReportAction.DISMISS
    with transaction.atomic():
        _lock_text(report.content_type, report.content_id)
        photos = _lock_photos(report) if remove else []
        report, related = _lock_related(report)
        is_csam = any(r.reason == CSAM_REASON for r in related)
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
        if remove:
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


UPLOAD_BLOCKED_STATEMENT = ("Un fitxer que has intentat pujar coincideix amb una llista de contingut il·legal conegut. "
                            "No s'ha publicat i el compte s'ha bloquejat.")


def register_upload_block(*, uid: str, refuge_id, hold_key: str, upload_id: str, provider: str, match_type: str,
                          category: str) -> uuid.UUID:
    refuge_pk = parse_uuid(refuge_id) if refuge_id else None
    with system_context():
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


_SELECT_REPORTS_SQL = """
SELECT id FROM moderation.media_reports
 WHERE (NOT legal_hold AND status = 'resolved' AND resolved_at < now() - make_interval(days => %s))
    OR (legal_hold AND coalesce(resolved_at, created_at) < now() - make_interval(days => %s))
 ORDER BY id LIMIT %s"""
_SELECT_NOTICES_SQL = """
SELECT n.id FROM moderation.moderation_notices n
 WHERE (n.created_at < now() - make_interval(days => %s) AND NOT EXISTS (
            SELECT 1 FROM moderation.media_reports r WHERE r.id = n.report_id AND r.legal_hold))
    OR EXISTS (SELECT 1 FROM moderation.media_reports r
                WHERE r.id = n.report_id AND r.legal_hold
                  AND coalesce(r.resolved_at, r.created_at) < now() - make_interval(days => %s))
 ORDER BY n.id LIMIT %s"""


_SELECT_REMOVED_MEDIA_SQL = """
SELECT m.key, m.thumb_key FROM refuges.refuge_media m
 WHERE m.status = 'removed' AND m.uploaded_at < now() - make_interval(months => %(months)s)
   AND NOT EXISTS (SELECT 1 FROM moderation.media_reports r
                    WHERE r.refuge_id = m.refuge_id AND r.media_key = m.key
                      AND (r.status = 'pending' OR r.resolved_at >= now() - make_interval(months => %(months)s)))
   AND NOT EXISTS (SELECT 1 FROM moderation.moderation_notices n
                    WHERE n.refuge_id = m.refuge_id AND n.media_key = m.key
                      AND n.created_at >= now() - make_interval(months => %(months)s))
 ORDER BY m.key LIMIT %(limit)s FOR UPDATE OF m SKIP LOCKED"""


def purge_removed_media(batch_size: int = 500) -> int:
    total = 0
    while True:
        with system_context():
            with connection.cursor() as cur:
                cur.execute(_SELECT_REMOVED_MEDIA_SQL, {'months': APPEAL_MONTHS, 'limit': batch_size})
                rows = cur.fetchall()
            RefugeMedia.objects.filter(pk__in=[key for key, _ in rows]).delete()
            keys = [key for row in rows for key in row if key]
            if keys and r2_media_service.get_refugi_media_service().delete_files(keys)['failed']:
                raise MediaPurgeError("R2 no ha esborrat tots els fitxers retirats del lot")
        total += len(rows)
        if len(rows) < batch_size:
            return total


_SELECT_EXPIRED_EVIDENCE_SQL = """
SELECT f.key FROM unnest(%(keys)s::text[], %(stored_at)s::timestamptz[]) AS f(key, stored_at)
 WHERE f.stored_at < now() - make_interval(days => %(days)s)
   AND NOT EXISTS (SELECT 1 FROM moderation.media_reports r
                    WHERE r.legal_hold AND f.key IN (r.media_key, %(prefix)s || r.media_key)
                      AND coalesce(r.resolved_at, r.created_at) >= now() - make_interval(days => %(days)s))"""


def purge_expired_evidence() -> int:
    """
    Es tria per la data del fitxer i no des de la denúncia: la BD no apunta la miniatura ni les fotos d'una experiència.
    S'ha de cridar abans de `purge_expired`: si R2 falla, la denúncia s'ha de quedar.
    """
    service = r2_media_service.get_refugi_media_service()
    held = list(service.list_files(HOLD_PREFIX))
    if not held:
        return 0
    keys, stored_at = zip(*held)
    with system_context():
        with connection.cursor() as cur:
            cur.execute(_SELECT_EXPIRED_EVIDENCE_SQL, {
                'keys': list(keys), 'stored_at': list(stored_at), 'prefix': HOLD_PREFIX,
                'days': audit.LEGAL_HOLD_RETENTION_DAYS})
            expired = [row[0] for row in cur.fetchall()]
    if expired and service.delete_files(expired)['failed']:
        raise MediaPurgeError("R2 no ha esborrat totes les proves caducades")
    return len(expired)


def purge_expired(batch_size: int = 5000) -> Dict[str, int]:
    days = [RETENTION_DAYS, audit.LEGAL_HOLD_RETENTION_DAYS]
    notices = purge_in_batches('moderation.moderation_notices', _SELECT_NOTICES_SQL, days, batch_size)
    reports = purge_in_batches('moderation.media_reports', _SELECT_REPORTS_SQL, days, batch_size)
    return {'reports': reports, 'notices': notices}
