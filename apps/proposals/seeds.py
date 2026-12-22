"""Seed de `proposals`: una proposta pendent de cada acció i una de rebutjada."""
from django.db.models.functions import Now

from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_name, seed_uid
from apps.proposals.models import RefugeProposal

REQUIRES = ('core',)

CLEANUP = [
    ('proposals.refuge_proposals',
     f'starts_with(creator_uid, %(uid)s) OR {OF_SEED_REFUGE} OR starts_with(id::text, %(id)s) '
     "OR starts_with(payload->>'name', %(name)s) OR starts_with(refuge_snapshot->>'name', %(name)s)"),
]


def load(s):
    snapshot = {'id': str(seed_id('cim')), 'name': seed_name('cim')}
    s.create(RefugeProposal, id=seed_id('proposta-crear'), action='create', creator_id=seed_uid('anna'),
             payload={'name': seed_name('nou'), 'coord': {'lat': 33.0, 'long': -43.0}}, comment='Refugi nou')
    s.create(RefugeProposal, id=seed_id('proposta-canviar'), action='update', creator_id=seed_uid('anna'),
             refuge_id=seed_id('cim'), refuge_snapshot=snapshot, payload={'places': 6})
    s.create(RefugeProposal, id=seed_id('proposta-esborrar'), action='delete', creator_id=seed_uid('biel'),
             refuge_id=seed_id('cim'), refuge_snapshot=snapshot, comment='Ja no existeix')
    s.create(RefugeProposal, id=seed_id('proposta-rebutjada'), action='update', status='rejected',
             creator_id=seed_uid('biel'), refuge_id=seed_id('cim'), refuge_snapshot=snapshot, payload={'places': 99},
             reviewer_id=seed_uid('admin'), reviewed_at=Now(), rejection_reason='Dada incorrecta')
