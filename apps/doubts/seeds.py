"""Seed de `doubts`: un dubte amb un fil de respostes i un sense resposta."""
from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_uid
from apps.doubts.models import Answer, Doubt

REQUIRES = ('core',)

CLEANUP = [
    ('activity.answers', 'starts_with(creator_uid, %(uid)s) OR doubt_id IN '
     f'(SELECT id FROM activity.doubts WHERE {OF_SEED_REFUGE})'),
    ('activity.doubts', f'{OF_SEED_REFUGE} OR starts_with(creator_uid, %(uid)s)'),
]


def load(s):
    s.create(Doubt, id=seed_id('dubte-aigua'), refuge_id=seed_id('llac'), creator_id=seed_uid('anna'),
             message='Hi ha aigua a l\'estiu?')
    s.create(Doubt, id=seed_id('dubte-sol'), refuge_id=seed_id('cim'), creator_id=seed_uid('biel'),
             message='Es pot arribar amb neu?')
    s.create(Answer, id=seed_id('resposta-1'), doubt_id=seed_id('dubte-aigua'), creator_id=seed_uid('biel'),
             message='Sí, a la font del costat.')
    s.create(Answer, id=seed_id('resposta-2'), doubt_id=seed_id('dubte-aigua'), creator_id=seed_uid('anna'),
             parent_answer_id=seed_id('resposta-1'), message='Moltes gràcies!')
