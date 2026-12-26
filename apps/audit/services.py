"""
Registre d'auditoria (art. 32 RGPD / DSA) a PostgreSQL: `audit.audit_logs` (docs/design/postgres-schema.md §2.24).

`audit_log_service.log(actor_uid, action, target_type=None, target_id=None, metadata=None) -> bool`.

- **Mai trenca el flux de negoci**: l'`INSERT` va dins un *savepoint* i qualsevol error (CHECK, FK, RLS, BD caiguda)
  es registra al log i retorna `False`; la transacció del cridant continua viva.
- Actor `'system'`/`None`/`''` -> `actor_uid` NULL, escrit amb un `system_context()` acotat a aquesta sentència (la RLS
  només deixa escriure com a «sistema» amb `{SYS}`). Un actor que no és el del context de RLS no es pot falsificar.
- L'usuari afectat (`target_type == 'user'`) va a `subject_uid` (FK `CASCADE`), no a `target_id` ni a `metadata`.
- `legal_hold` (CSAM) es deriva de l'acció i les metadades: la fila no cau amb l'usuari (es desvincula) i es conserva
  5 anys en lloc de 365 dies. El registre és immutable (`app` no té `UPDATE`): el `legal_hold` no és retroactiu.
- Unes `metadata` que no hi caben (16 KB) es desen reduïdes, amb `truncated: true`: l'entrada no es perd.
- No s'hi han de posar dades personals innecessàries (ni UID a `metadata`, ni bytes, ni URLs, ni dates de naixement).
"""
import json
import logging
from contextlib import nullcontext
from typing import Any, Dict, Optional

from django.db import IntegrityError, connection, transaction

from apps.core.db_errors import constraint_name
from apps.core.purge import purge_in_batches
from apps.core.rls import system_context

logger = logging.getLogger(__name__)

AUDIT_RETENTION_DAYS = 365
LEGAL_HOLD_RETENTION_DAYS = 1826        # 5 anys (decisió N2, pendent d'assessorament legal)
SYSTEM_ACTOR = 'system'

TARGET_TYPE_MAX = 32
TARGET_ID_MAX = 500
UID_MAX = 128
METADATA_CHECK = 'audit_logs_metadata_ck'       # `CHECK` de la BD: objecte JSON de menys de 16 KB
SHORT_LIST_ITEMS = 50
SHORT_TEXT_CHARS = 500

# Accions registrades
ACTION_UPLOAD_INTENT = 'media.upload_intent'
ACTION_UPLOAD_CONFIRM = 'media.upload_confirm'
ACTION_MEDIA_DELETE = 'media.delete'
ACTION_MEDIA_LIST = 'media.list'
ACTION_REPORT_CREATE = 'media.report'
ACTION_TEXT_REPORT_CREATE = 'text.report'
ACTION_MODERATION_RESOLVE = 'moderation.resolve'
ACTION_MODERATION_AUTO_HIDE = 'moderation.auto_hide'
ACTION_MODERATION_HASH_BLOCK = 'moderation.hash_block'
ACTION_USER_BLOCKED = 'moderation.user_blocked'
ACTION_USER_UNBLOCKED = 'moderation.user_unblocked'
ACTION_USER_RATE_BLOCKED = 'security.user_rate_blocked'      # bloqueig automàtic (apps/core/rate_limit.py)
ACTION_USER_RATE_UNBLOCKED = 'security.user_rate_unblocked'
ACTION_REPORTS_LIST = 'moderation.reports_list'
ACTION_AGE_CONFIRMED = 'user.age_confirmed'
ACTION_USER_DELETED = 'user.deleted'

_CSAM_BLOCK_REASONS = ('csam_confirmed', 'moderation_hash_match')

_INSERT_SQL = (
    'INSERT INTO audit.audit_logs (actor_uid, subject_uid, action, target_type, target_id, metadata, legal_hold, '
    'expire_at) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, now() + make_interval(days => %s))')
# `expire_at` ja és el termini de cada fila (365 dies o 5 anys). Sense `FOR UPDATE`: `app` no té `UPDATE`.
_EXPIRED_SQL = 'SELECT id FROM audit.audit_logs WHERE expire_at < now() ORDER BY expire_at LIMIT %s'


def _shorten(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """
    Versió reduïda de `metadata` per a una entrada massa gran: de cada llista, els primers elements i el total
    (`<clau>_count`); de la resta de valors llargs, un tros del text. Els valors curts no canvien.
    """
    short: Dict[str, Any] = {'truncated': True}
    for key, value in metadata.items():
        if isinstance(value, (list, tuple)) and len(value) > SHORT_LIST_ITEMS:
            short[f'{key}_count'] = len(value)
            value = value[:SHORT_LIST_ITEMS]
        elif len(text := json.dumps(value, default=str)) > SHORT_TEXT_CHARS:
            value = (value if isinstance(value, str) else text)[:SHORT_TEXT_CHARS]
        short[key] = value
    return short


def is_legal_hold(action: str, metadata: Optional[Dict[str, Any]] = None) -> bool:
    """Si l'entrada és evidència CSAM (conservació de 5 anys i desvinculació en esborrar l'usuari)."""
    meta = metadata if isinstance(metadata, dict) else {}
    if action == ACTION_MODERATION_HASH_BLOCK:
        return True
    if action == ACTION_USER_BLOCKED:
        return meta.get('reason') in _CSAM_BLOCK_REASONS
    if action == ACTION_MODERATION_RESOLVE:
        return meta.get('csam') is True
    if action in (ACTION_REPORT_CREATE, ACTION_TEXT_REPORT_CREATE):
        return meta.get('reason') == 'child_sexual_abuse'
    return False


class AuditLogService:
    """Servei d'escriptura del registre d'auditoria"""

    def log(self, actor_uid: Optional[str], action: str, target_type: Optional[str] = None,
            target_id: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None) -> bool:
        """
        Escriu una entrada d'auditoria. Retorna `True` si s'ha escrit; mai llança ni avorta la transacció del cridant.
        """
        try:
            is_system = actor_uid in (None, '', SYSTEM_ACTOR)
            legal_hold = is_legal_hold(action, metadata)
            subject_uid = None
            if target_type == 'user':
                subject_uid, target_id = (str(target_id)[:UID_MAX] if target_id else None), None
            metadata = {} if metadata is None else metadata

            def insert(meta):
                with transaction.atomic(), connection.cursor() as cur:
                    cur.execute(_INSERT_SQL, [
                        None if is_system else actor_uid, subject_uid, action,
                        target_type[:TARGET_TYPE_MAX] if target_type else None,
                        str(target_id)[:TARGET_ID_MAX] if target_id is not None else None,
                        json.dumps(meta, default=str), legal_hold,
                        LEGAL_HOLD_RETENTION_DAYS if legal_hold else AUDIT_RETENTION_DAYS])

            with system_context() if is_system else nullcontext():
                try:
                    insert(metadata)
                except IntegrityError as exc:
                    if constraint_name(exc) != METADATA_CHECK or not isinstance(metadata, dict):
                        raise
                    logger.warning("Metadades d'auditoria massa grans (%s): es desen reduïdes", action)
                    try:
                        insert(_shorten(metadata))
                    except IntegrityError:
                        insert({'truncated': True})
            return True
        except Exception:
            logger.exception("No s'ha pogut escriure l'entrada d'auditoria %s", action)
            return False


audit_log_service = AuditLogService()


def purge_expired(batch_size: int = 5000) -> int:
    """Esborra les entrades caducades (`expire_at < now()`) en lots de `batch_size`; retorna quantes."""
    return purge_in_batches('audit.audit_logs', _EXPIRED_SQL, [], batch_size)
