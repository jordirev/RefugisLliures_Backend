import logging
import uuid
from datetime import date
from typing import Any, Dict, Optional

from django.conf import settings
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import F
from django.db.models.functions import Now
from firebase_admin import auth as firebase_auth

from apps.audit import services as audit
from apps.uploads.media import r2_media_service
from apps.core.age_utils import is_old_enough
from apps.core.ids import parse_uuid
from apps.core.timezone_utils import isoformat_madrid
from apps.core.rls import rls_context, system_context
from apps.experiences.models import Experience
from apps.notifications import services as notification_services
from apps.refuges import selectors as refuge_selectors
from apps.proposals.models import RefugeProposal
from apps.refuges.models import RefugeMedia
from apps.renovations import services as renovation_services
from apps.uploads.models import UploadIntent

from . import selectors
from .models import FavouriteRefuge, UserAccount, UserAvatar, UserPublicProfile, VisitedRefuge

logger = logging.getLogger(__name__)

# Edat mínima per usar l'app (RGPD art. 8 / LOPDGDD art. 7 → 14; l'app exigeix 16)
AGE_THRESHOLD = 16


class UserAlreadyExists(Exception):
    pass


class UserNotFound(Exception):
    pass


class UserUnderage(Exception):
    pass


class RefugeNotFound(Exception):
    pass


class AvatarNotFound(Exception):
    pass


class AvatarStorageError(Exception):
    pass


class UserDeletionError(Exception):
    pass


class ProtectedAccount(Exception):
    pass


class FirebaseAccountNotFound(Exception):
    pass


def _firebase_account_exists(uid: str) -> bool:
    try:
        firebase_auth.get_user(uid)
    except firebase_auth.UserNotFoundError:
        return False
    return True


def _delete_firebase_account(uid: str) -> None:
    try:
        firebase_auth.delete_user(uid)
    except firebase_auth.UserNotFoundError:
        logger.warning("Esborrat d'usuari: el compte de Firebase Auth ja no existia")
    except Exception as exc:
        raise UserDeletionError("Firebase Auth no ha esborrat el compte") from exc


def create_user(*, uid: str, username: str = '', language: Optional[str] = None,
                birth_date: Optional[date] = None) -> UserAccount:
    fields: Dict[str, Any] = {}
    if birth_date is not None:
        if not is_old_enough(birth_date, AGE_THRESHOLD):
            raise UserUnderage()
        fields.update(age_confirmed_at=Now(), age_threshold=AGE_THRESHOLD)
    if not _firebase_account_exists(uid):
        raise FirebaseAccountNotFound()
    if language:
        fields['language_id'] = language
    try:
        with transaction.atomic():
            user = UserAccount.objects.create(uid=uid, **fields)
            UserPublicProfile.objects.create(user=user, username=username or '')
    except IntegrityError:
        if UserAccount.objects.filter(pk=uid).exists():
            raise UserAlreadyExists(f'Usuari amb UID {uid} ja existeix') from None
        raise
    return user


def ensure_user(uid: str) -> None:
    with transaction.atomic():
        UserAccount.objects.bulk_create([UserAccount(uid=uid)], ignore_conflicts=True)
        UserPublicProfile.objects.bulk_create([UserPublicProfile(user_id=uid)], ignore_conflicts=True)


def update_user(uid: str, *, username: Optional[str] = None, language: Optional[str] = None) -> None:
    with transaction.atomic():
        if language is not None and not UserAccount.objects.filter(pk=uid).update(language_id=language):
            raise UserNotFound()
        if username is not None:
            if not UserPublicProfile.objects.filter(pk=uid).update(username=username, updated_at=Now()):
                raise UserNotFound()


def confirm_age(uid: str, birth_date: date) -> None:
    if not is_old_enough(birth_date, AGE_THRESHOLD):
        raise UserUnderage()
    if not UserAccount.objects.filter(pk=uid).update(age_confirmed_at=Now(), age_threshold=AGE_THRESHOLD):
        raise UserNotFound()
    audit.audit_log_service.log(uid, audit.ACTION_AGE_CONFIRMED, 'user', uid, {'age_threshold': AGE_THRESHOLD})


def _refuge_pk(refuge_id) -> uuid.UUID:
    pk = parse_uuid(refuge_id)
    if pk is None or not refuge_selectors.refuge_exists(pk):
        raise RefugeNotFound(f'Refugi amb ID {refuge_id} no trobat')
    return pk


def _add(model, uid: str, refuge_id) -> uuid.UUID:
    pk = _refuge_pk(refuge_id)
    model.objects.bulk_create([model(user_id=uid, refuge_id=pk)], ignore_conflicts=True)
    return pk


def _remove(model, uid: str, refuge_id) -> None:
    pk = _refuge_pk(refuge_id)
    model.objects.filter(user_id=uid, refuge_id=pk).delete()


def add_favourite(uid: str, refuge_id) -> uuid.UUID:
    return _add(FavouriteRefuge, uid, refuge_id)


def remove_favourite(uid: str, refuge_id) -> None:
    _remove(FavouriteRefuge, uid, refuge_id)


def add_visited(uid: str, refuge_id, visited_on: Optional[date] = None) -> VisitedRefuge:
    pk = _refuge_pk(refuge_id)
    with connection.cursor() as cur:
        cur.execute(
            'INSERT INTO users.user_visited_refuges AS v (user_uid, refuge_id, visited_on) VALUES (%s, %s, %s) '
            'ON CONFLICT (user_uid, refuge_id) DO UPDATE SET visited_on = greatest(v.visited_on, EXCLUDED.visited_on) '
            'RETURNING visited_on', [uid, pk, visited_on])
        return VisitedRefuge(user_id=uid, refuge_id=pk, visited_on=cur.fetchone()[0])


def remove_visited(uid: str, refuge_id) -> None:
    _remove(VisitedRefuge, uid, refuge_id)


def increment_moderation_strikes(uid: str) -> Optional[int]:
    with system_context():
        if not UserAccount.objects.filter(pk=uid).update(moderation_strikes=F('moderation_strikes') + 1):
            return None
        return UserAccount.objects.filter(pk=uid).values_list('moderation_strikes', flat=True).get()


def set_blocked(uid: str, blocked: bool = True, reason: Optional[str] = None, *, reset_strikes: bool = False) -> bool:
    changes = ({'is_blocked': True, 'blocked_reason': reason, 'blocked_at': Now()} if blocked
               else {'is_blocked': False, 'blocked_reason': None, 'blocked_at': None})
    if reset_strikes and not blocked:
        changes['moderation_strikes'] = 0
    with system_context():
        accounts = UserAccount.objects.filter(pk=uid)
        if blocked and reason == 'strikes':
            accounts = accounts.filter(is_blocked=False)
        return bool(accounts.update(**changes))


def update_avatar_metadata(uid: str, metadata: Dict[str, Any]) -> bool:
    with system_context():
        if not UserAccount.objects.select_for_update().filter(pk=uid).exists():
            return False
        old = UserAvatar.objects.filter(user_id=uid)
        metadata['replaced_keys'] = [k for keys in old.values_list('key', 'thumb_key') for k in keys if k]
        old.delete()
        avatar = UserAvatar.objects.create(
            key=metadata['key'], user_id=uid, thumb_key=metadata.get('thumb_key'),
            content_type=metadata['content_type'], width=metadata.get('width'), height=metadata.get('height'),
            size_bytes=metadata.get('size'), blurhash=metadata.get('blurhash'))
    metadata['uploaded_at'] = isoformat_madrid(avatar.uploaded_at)
    return True


def delete_avatar(uid: str, media_service=None) -> None:
    avatar = selectors.get_avatar(uid)
    if avatar is None:
        raise AvatarNotFound("L'usuari no té cap avatar")
    service = media_service or r2_media_service.get_user_avatar_service()
    with transaction.atomic():
        UserAvatar.objects.filter(pk=avatar.key).delete()
        try:
            stored = service.delete_file(avatar.key)
        except Exception as exc:
            raise AvatarStorageError("R2 ha fallat en esborrar l'avatar") from exc
        if not stored:
            raise AvatarStorageError("R2 no ha esborrat l'avatar")
    if avatar.thumb_key:
        service.delete_best_effort([avatar.thumb_key], "miniatura d'avatar")


_AUTO_REPORTS_SQL = """
INSERT INTO moderation.media_reports
    (refuge_id, media_key, reporter_uid, reason, details, media_creator_uid, priority, source)
SELECT m.refuge_id, m.key, NULL, 'other', 'reporter_account_deleted', m.creator_uid, 'high', 'automatic'
  FROM refuges.refuge_media m
 WHERE m.status = 'hidden_pending_review'
   AND m.creator_uid <> %(uid)s
   AND (m.experience_id IS NULL
        OR NOT EXISTS (SELECT 1 FROM activity.experiences e WHERE e.id = m.experience_id AND e.creator_uid = %(uid)s))
   AND EXISTS     (SELECT 1 FROM moderation.media_reports r
                    WHERE r.refuge_id = m.refuge_id AND r.media_key = m.key
                      AND r.status = 'pending' AND r.reporter_uid = %(uid)s)
   AND NOT EXISTS (SELECT 1 FROM moderation.media_reports r
                    WHERE r.refuge_id = m.refuge_id AND r.media_key = m.key AND r.status = 'pending'
                      AND (r.reporter_uid IS DISTINCT FROM %(uid)s OR r.legal_hold))
ON CONFLICT DO NOTHING
"""


def _collect_r2_keys(uid: str) -> list:
    keys = []
    for key, thumb in UserAvatar.objects.filter(user_id=uid).values_list('key', 'thumb_key'):
        keys += [key, thumb]
    with system_context():        # els mitjans amagats d'un altre a les seves experiències no són visibles per a ell
        # Dues consultes amb índex (`refuge_media_creator_idx` i `refuge_media_experience_idx`) en lloc d'una amb `OR`
        # entre columna i subconsulta, que feia un *seq scan* de `refuge_media` (EXPLAIN verificat).
        own = RefugeMedia.objects.filter(creator_id=uid)
        in_own_experiences = RefugeMedia.objects.filter(
            experience_id__in=Experience.objects.filter(creator_id=uid).values('id'))
        for queryset in (own, in_own_experiences):
            for key, thumb in queryset.values_list('key', 'thumb_key'):
                keys += [key, thumb]
    keys += list(UploadIntent.objects.filter(user_id=uid).values_list('quarantine_key', flat=True))
    return [k for k in dict.fromkeys(keys) if k]


def _delete_r2_keys(keys: list, media_service=None) -> None:
    if not keys:
        return
    service = media_service or r2_media_service.get_refugi_media_service()
    try:
        result = service.delete_files(keys)
    except Exception as exc:
        raise UserDeletionError("R2 ha fallat en esborrar els fitxers de l'usuari") from exc
    if result.get('failed'):
        logger.error("R2: %d fitxers de l'usuari no s'han pogut esborrar", len(result['failed']))
        raise UserDeletionError("R2 no ha esborrat tots els fitxers de l'usuari")


DEADLOCK_SQLSTATE = '40P01'
DELETE_DEADLOCK_RETRIES = 2


def _delete_user_data(uid: str, media_service=None) -> bool:
    with rls_context(uid):
        if not UserAccount.objects.select_for_update().filter(pk=uid).exists():
            return False
        keys = _collect_r2_keys(uid)
        renovation_services.delete_current_by_creator(uid)
        renovation_services.clear_past_texts(uid)
        with system_context():
            with connection.cursor() as cur:
                cur.execute(_AUTO_REPORTS_SQL, {'uid': uid})
            RefugeProposal.objects.filter(creator_id=uid).update(comment=None)
        UserAccount.objects.filter(pk=uid).delete()
        audit.audit_log_service.log(None, audit.ACTION_USER_DELETED)
        with connection.cursor() as cur:
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
        _delete_r2_keys(keys, media_service)
    return True


def delete_user(uid: str, media_service=None) -> None:
    if uid in settings.PROTECTED_ACCOUNT_UIDS:
        raise ProtectedAccount
    push_tokens = notification_services.device_tokens(uid)
    for attempt in range(DELETE_DEADLOCK_RETRIES + 1):
        try:
            _delete_user_data(uid, media_service)
            break
        except OperationalError as exc:
            # Un `DELETE` pot creuar-se amb un flux de moderació que bloqueja primer el mitjà i després l'usuari
            # (`media_creator_uid`); Postgres tria una víctima. La transacció s'ha desfet sencera: es reintenta.
            if getattr(exc.__cause__, 'sqlstate', None) != DEADLOCK_SQLSTATE or attempt == DELETE_DEADLOCK_RETRIES:
                raise
            logger.warning("Esborrat d'usuari: deadlock, reintent %d", attempt + 1)
    notification_services.forget_installations(push_tokens)
    _delete_firebase_account(uid)
