"""Seed d'`audit`: una entrada vigent, una de caducada (la que esborra `purge_audit_logs`) i una del sistema."""
from datetime import timedelta

from django.db.models.functions import Now

from apps.audit.models import AuditLog
from apps.core.seeding import mentions_seed_refuge, seed_id, seed_uid

REQUIRES = ('core',)

CLEANUP = [
    # L'actor pot ser NULL (sistema, o CSAM desvinculada en esborrar l'usuari): també es mira l'objecte de l'acció.
    # Les de les pujades bloquejades les esborra `apps/moderation/seeds.py`.
    ('audit.audit_logs',
     'starts_with(actor_uid, %(uid)s) OR starts_with(subject_uid, %(uid)s) OR starts_with(id::text, %(id)s) '
     f"OR {mentions_seed_refuge('target_id')} OR {mentions_seed_refuge('metadata::text')}"),
]


def load(s):
    llac = str(seed_id('llac'))
    s.create(AuditLog, id=seed_id('auditoria-vigent'), actor_id=seed_uid('anna'), action='media.list',
             target_type='refuge', target_id=llac, metadata={'count': 2})
    s.create(AuditLog, id=seed_id('auditoria-caducada'), actor_id=seed_uid('anna'), action='media.list',
             target_type='refuge', target_id=llac, created_at=Now() - timedelta(days=400),
             expire_at=Now() - timedelta(days=35))
    s.create(AuditLog, id=seed_id('auditoria-sistema'), action='moderation.auto_hide', target_type='media',
             target_id=s.media_key('llac', 'foto-oculta'), metadata={'refuge_id': llac, 'trigger_reason': 'my_image'})
