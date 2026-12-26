"""Descripció dels refugis en l'idioma d'`Accept-Language`: detall, cerca, propostes, pendents i restriccions de la BD."""
import json
from io import StringIO
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.rls import system_context
from apps.proposals import services as proposals
from apps.refuges.models import Refuge
from apps.refuges.tests.helpers import as_owner, make_refuge, make_user
from apps.refuges.translations import LANGUAGES, text_hash, translation_hashes

pytestmark = [pytest.mark.django_db, pytest.mark.integration]

TEXTS = {'ca': 'Cabana de pastor', 'es': 'Cabaña de pastor', 'en': "Shepherd's hut"}


@pytest.fixture
def refuge():
    return make_refuge('Traduït', description='Cabane de berger', description_translations=TEXTS, altitude=1234,
                       description_translation_hashes=translation_hashes('Cabane de berger', ('fr', *TEXTS)))


@pytest.mark.parametrize('header, expected', [('ca', TEXTS['ca']), ('es-ES', TEXTS['es']), ('en', TEXTS['en']),
                                              ('fr', 'Cabane de berger'), ('de', 'Cabane de berger')])
def test_detall_i_cerca_en_l_idioma_demanat(refuge, header, expected):
    client = APIClient()
    detail = client.get(f'/api/refuges/{refuge.pk}/', headers={'Accept-Language': header})
    search = client.get('/api/refuges/?altitude_min=1234&altitude_max=1234', headers={'Accept-Language': header})
    assert detail.json()['description'] == expected
    assert [r['description'] for r in search.json()['results']] == [expected]
    for response in (detail, search):
        assert 'Accept-Language' in response['Vary']
    assert 'description_translations' not in detail.json()


def test_la_foto_de_la_proposta_es_en_l_idioma_de_qui_proposa(refuge):
    make_user('u1')
    with system_context():
        proposal = proposals.create_proposal(creator_uid='u1', action='update', refuge_id=refuge.pk,
                                             payload={'places': 3}, language='ca')
    assert proposal.refuge_snapshot['description'] == TEXTS['ca']


def pending():
    out = StringIO()
    call_command('pending_translations', stdout=out)
    return {row['name']: row for row in json.loads(out.getvalue())}


@pytest.mark.parametrize('payload, shown, languages', [
    ({'description': 'Nou text'}, 'Nou text', list(LANGUAGES)),
    ({'places': 3}, TEXTS['ca'], [lang for lang in LANGUAGES if lang not in ('fr', *TEXTS)]),
])
def test_editar_la_descripcio_la_deixa_pendent_de_traduir(refuge, payload, shown, languages):
    with system_context():
        proposals._apply_update(SimpleNamespace(
            payload=payload, refuge_snapshot=None, refuge_id=refuge.pk, created_at=timezone.now()))
    detail = APIClient().get(f'/api/refuges/{refuge.pk}/', headers={'Accept-Language': 'ca'})
    assert detail.json()['description'] == shown
    row = pending()['Traduït']
    assert row['languages'] == languages and row['old_translations'] == TEXTS
    assert row['hash'] == text_hash(row['description'])


def test_nomes_surten_els_pendents(refuge):
    make_refuge('Sense text')
    make_refuge('Al dia', description='Cabane', description_translation_hashes=translation_hashes('Cabane', LANGUAGES))
    assert set(pending()) == {'Traduït'}


@pytest.mark.parametrize('column, constraint', [
    ('description_translations', 'refuges_translations_ck'),
    ('description_translation_hashes', 'refuges_translation_hashes_ck'),
])
@pytest.mark.parametrize('value', [[], 'text', 3])
def test_la_bd_nomes_accepta_un_objecte(refuge, column, constraint, value):
    with pytest.raises(IntegrityError, match=constraint), transaction.atomic(), as_owner():
        Refuge.objects.filter(pk=refuge.pk).update(**{column: value})
