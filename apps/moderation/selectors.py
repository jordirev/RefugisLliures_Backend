"""
Lectures de `moderation` (substitueixen els DAOs de Firestore; docs/design/postgres-schema.md §2.20–§2.22, §5.3).

- `list_reports`: **una sola consulta** amb `LEFT JOIN refuges.refuge_media` (cap N+1 per refugi). Cal ser admin (RLS).
- `list_text_reports`: el mateix per als textos, amb el nom del refugi i el text actual.
- `get_text`: el text que es denuncia (experiència, dubte o resposta).
- `list_notices`: els avisos de l'usuari, més recents primer (RLS: només els propis o admin).
- `hash_match`: la llista de hashes és il·legible per a `app`; només es consulta `moderation.fn_hash_match`.
"""
from types import SimpleNamespace
from typing import List, NamedTuple, Optional
from uuid import UUID

from django.db import connection

from apps.core.ids import parse_uuid
from apps.doubts.models import Answer, Doubt
from apps.experiences import selectors as experience_selectors

from .hashing import phash_hex_to_signed
from .models import ContentType, ModerationNotice

# Columnes de la denúncia i del mitjà (prefix `m_`) del `LEFT JOIN`. Només s'uneix el mitjà del mateix refugi de la
# denúncia: una clau d'una altra ubicació o una `moderation-hold/...` (evidència) no en tenen previsualització.
_LIST_SQL = """
SELECT r.id, r.refuge_id, r.media_key, r.reporter_uid, r.reason, r.details, r.media_creator_uid, r.status, r.priority,
       r.created_at, r.resolved_at, r.resolved_by, r.action, r.statement, r.source,
       m.key, m.thumb_key, m.media_type, m.width, m.height, m.blurhash, m.creator_uid, m.uploaded_at, m.taken_at,
       m.experience_id, m.external_source_url, m.status
  FROM moderation.media_reports r
  LEFT JOIN refuges.refuge_media m ON m.key = r.media_key AND m.refuge_id = r.refuge_id
 WHERE r.status = %s AND r.content_type = 'media'
 ORDER BY r.priority, r.created_at, r.id"""      # 'high' < 'normal': alta prioritat primer
# Noms dels atributs dels models: `report_to_dict` i `media_to_dict` serveixen per a una instància i per a una fila.
_REPORT_COLUMNS = ('pk', 'refuge_id', 'media_key', 'reporter_id', 'reason', 'details', 'media_creator_id', 'status',
                   'priority', 'created_at', 'resolved_at', 'resolved_by_id', 'action', 'statement', 'source')
_MEDIA_COLUMNS = ('key', 'thumb_key', 'media_type', 'width', 'height', 'blurhash', 'creator_id', 'uploaded_at',
                  'taken_at', 'experience_id', 'external_source_url', 'status')


def list_reports(status: str) -> List[SimpleNamespace]:
    """
    Denúncies amb `status`, ordenades per `(priority, created_at, id)`: un objecte amb els atributs de `MediaReport` i
    `media` (els de `RefugeMedia`) o `None` si el mitjà ja no existeix.
    """
    with connection.cursor() as cur:
        cur.execute(_LIST_SQL, [status])
        rows = cur.fetchall()
    split = len(_REPORT_COLUMNS)
    result = []
    for row in rows:
        media = row[split:]
        result.append(SimpleNamespace(
            **dict(zip(_REPORT_COLUMNS, row)),
            media=SimpleNamespace(**dict(zip(_MEDIA_COLUMNS, media))) if media[0] is not None else None))
    return result


# `current_text`: el d'ara (l'autor d'una experiència la pot editar), o `NULL` si el text ja no existeix.
_LIST_TEXT_SQL = """
SELECT r.id, r.content_type, r.content_id, r.content_text, r.refuge_id, r.reporter_uid, r.reason, r.details,
       r.media_creator_uid, r.status, r.priority, r.created_at, r.resolved_at, r.resolved_by, r.action, r.statement,
       r.source, r.removed_text, f.name, coalesce(e.comment, d.message, a.message)
  FROM moderation.media_reports r
  LEFT JOIN refuges.refuges f ON f.id = r.refuge_id
  LEFT JOIN activity.experiences e ON r.content_type = 'experience' AND e.id = r.content_id
  LEFT JOIN activity.doubts d ON r.content_type = 'doubt' AND d.id = r.content_id
  LEFT JOIN activity.answers a ON r.content_type = 'answer' AND a.id = r.content_id
 WHERE r.status = %s AND r.content_type <> 'media'
 ORDER BY r.priority, r.created_at, r.id"""
_TEXT_COLUMNS = ('pk', 'content_type', 'content_id', 'content_text', 'refuge_id', 'reporter_id', 'reason', 'details',
                 'media_creator_id', 'status', 'priority', 'created_at', 'resolved_at', 'resolved_by_id', 'action',
                 'statement', 'source', 'removed_text', 'refuge_name', 'current_text')


def list_text_reports(status: str) -> List[SimpleNamespace]:
    """Denúncies de textos amb `status`, en el mateix ordre que `list_reports`: 1 consulta. Cal ser admin (RLS)."""
    with connection.cursor() as cur:
        cur.execute(_LIST_TEXT_SQL, [status])
        return [SimpleNamespace(**dict(zip(_TEXT_COLUMNS, row))) for row in cur.fetchall()]


class ReportableText(NamedTuple):
    id: UUID
    refuge_id: UUID
    creator_uid: str
    text: str


def get_text(content_type: str, content_id) -> Optional[ReportableText]:
    """El text d'una experiència, un dubte o una resposta (1 consulta); `None` si no existeix o l'ID no és un UUID."""
    if content_type == ContentType.EXPERIENCE:
        experience = experience_selectors.get_experience(content_id)
        return experience and ReportableText(experience.pk, experience.refuge_id, experience.creator_id,
                                             experience.comment)
    model, refuge = (Doubt, 'refuge_id') if content_type == ContentType.DOUBT else (Answer, 'doubt__refuge_id')
    pk = parse_uuid(content_id)
    row = pk and model.objects.filter(pk=pk).values_list('pk', refuge, 'creator_id', 'message').first()
    return ReportableText(*row) if row else None


def list_notices(uid: str) -> List[ModerationNotice]:
    """Avisos de moderació de l'usuari, més recents primer (desempat per `id` descendent)."""
    return list(ModerationNotice.objects.filter(user_id=uid).order_by('-created_at', '-id'))


class HashMatch(NamedTuple):
    entry_id: str
    category: str
    match_type: str        # 'sha256' | 'phash'


def hash_match(sha256: Optional[str] = None, phash_hex: Optional[str] = None) -> Optional[HashMatch]:
    """
    Coincidència amb la llista de hashes prohibits (sha256 exacte o pHash a distància de Hamming <= 6) via
    `moderation.fn_hash_match`. Un `phash_hex` invàlid no coincideix (no llança). Sense cap hash no fa cap consulta.
    """
    phash = None
    if phash_hex:
        try:
            phash = phash_hex_to_signed(phash_hex)
        except (ValueError, TypeError):
            phash = None
    if not sha256 and phash is None:
        return None
    with connection.cursor() as cur:
        cur.execute('SELECT entry_id, category, match_type FROM moderation.fn_hash_match(%s::text, %s::bigint)',
                    [sha256 or None, None if phash is None else str(phash)])    # text: -2**63 com a `int` no cap al literal
        row = cur.fetchone()
    return HashMatch(str(row[0]), row[1], row[2]) if row else None
