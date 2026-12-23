"""
Seed de `moderation`: de mitjans, una denúncia pendent i una de resolta amb el seu avís; de textos, una de pendent; i
una entrada de la llista de hashes.
"""
import base64
import hashlib

from django.db.models.functions import Now

from apps.core.seeding import OF_SEED_REFUGE, mentions_seed_refuge, seed_id, seed_uid
from apps.moderation.models import HashBlocklistEntry, MediaReport, ModerationNotice

REQUIRES = ('refuges', 'experiences')

HASH_SOURCE = 'seed'
# PNG de 4x4 píxels: la pujada d'aquests bytes exactes queda bloquejada. A la llista no hi va el pHash, així no pot
# coincidir amb cap altra imatge.
BLOCKED_IMAGE = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAP0lEQVR4nAE0AMv/AXCq0qPcuCwnCZSbuABSKgyRSLPh1aUuHPcC'
    'Wp/xzTPo33m61M4uAVyH9Au7N8y0UfIITZjwGbtFKMOdAAAAAElFTkSuQmCC')
CLEANUP = [
    # L'auditoria d'una pujada bloquejada només porta l'id de la pujada, que surt a la clau de la seva denúncia: s'ha
    # d'esborrar abans que la denúncia.
    ('audit.audit_logs',
     "target_type = 'upload' AND EXISTS (SELECT 1 FROM moderation.media_reports r "
     'WHERE starts_with(r.media_creator_uid, %(uid)s) AND position(target_id in r.media_key) > 0)'),
    ('moderation.moderation_notices', 'starts_with(user_uid, %(uid)s)'),
    # `media_key`: una denúncia `legal_hold` sobreviu a l'esborrat de l'usuari i del refugi, que queden a NULL.
    ('moderation.media_reports',
     f'starts_with(id::text, %(id)s) OR {OF_SEED_REFUGE} OR starts_with(reporter_uid, %(uid)s) '
     f'OR starts_with(media_creator_uid, %(uid)s) OR {mentions_seed_refuge("media_key")} '
     'OR starts_with(content_id::text, %(id)s) '
     # La d'un text no té clau: si l'usuari i el refugi ja no hi són, el refugi només surt a l'auditoria.
     "OR EXISTS (SELECT 1 FROM audit.audit_logs a WHERE a.action = 'text.report' "
     f"AND a.metadata->>'report_id' = media_reports.id::text AND ({mentions_seed_refuge('a.metadata::text')}))"),
    ('moderation.moderation_hash_blocklist', f"source = '{HASH_SOURCE}'"),
]


def load(s):
    s.create(MediaReport, id=seed_id('denuncia-pendent'), refuge_id=seed_id('llac'),
             media_key=s.media_key('llac', 'foto-oculta'), reporter_id=seed_uid('biel'), reason='my_image',
             media_creator_id=seed_uid('anna'), priority='high')
    s.create(MediaReport, id=seed_id('denuncia-resolta'), refuge_id=seed_id('cim'),
             media_key=s.media_key('cim', 'foto-retirada'), reporter_id=seed_uid('anna'), reason='fraud_scam_spam',
             media_creator_id=seed_uid('biel'), status='resolved', resolved_at=Now(), resolved_by_id=seed_uid('admin'),
             action='remove', statement='Publicitat')
    s.create(MediaReport, id=seed_id('denuncia-text'), content_type='experience',
             content_id=seed_id('experiencia-biel'), content_text='Experiència de prova de biel',
             refuge_id=seed_id('llac'), reporter_id=seed_uid('anna'), reason='misleading_irrelevant',
             media_creator_id=seed_uid('biel'))
    s.create(ModerationNotice, id=seed_id('avis-ocult'), user_id=seed_uid('anna'), type='content_hidden',
             statement='Contingut ocult de prova', refuge_id=seed_id('llac'), action='auto_hide', reason='my_image',
             media_key=s.media_key('llac', 'foto-oculta'), report_id=seed_id('denuncia-pendent'), automated=True)
    s.create(ModerationNotice, id=seed_id('avis-retirat'), user_id=seed_uid('biel'), type='content_removed',
             statement='Publicitat', refuge_id=seed_id('cim'), action='remove', reason='fraud_scam_spam',
             media_key=s.media_key('cim', 'foto-retirada'), report_id=seed_id('denuncia-resolta'))
    s.create(HashBlocklistEntry, id=seed_id('hash'), sha256=hashlib.sha256(BLOCKED_IMAGE).hexdigest(),
             category='other', source=HASH_SOURCE)
