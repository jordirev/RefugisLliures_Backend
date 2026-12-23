"""Descripció dels refugis en l'idioma d'`Accept-Language`: detall, cerca, propostes i restricció de la BD."""
import pytest
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from apps.core.rls import system_context
from apps.proposals import services as proposals
from apps.refuges.models import Refuge
from apps.refuges.tests.helpers import as_owner, make_refuge, make_user

pytestmark = [pytest.mark.django_db, pytest.mark.integration]

TEXTS = {'ca': 'Cabana de pastor', 'es': 'Cabaña de pastor', 'en': "Shepherd's hut"}


@pytest.fixture
def refuge():
    return make_refuge('Traduït', description='Cabane de berger', description_translations=TEXTS, altitude=1234)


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


@pytest.mark.parametrize('payload, kept', [({'description': 'Nou text'}, {}), ({'places': 3}, TEXTS)])
def test_canviar_la_descripcio_treu_les_traduccions_antigues(refuge, payload, kept):
    assert proposals._refuge_columns(payload).get('description_translations', TEXTS) == kept


@pytest.mark.parametrize('value', [[], 'text', 3])
def test_la_bd_nomes_accepta_un_objecte(refuge, value):
    with pytest.raises(IntegrityError, match='refuges_translations_ck'), transaction.atomic(), as_owner():
        Refuge.objects.filter(pk=refuge.pk).update(description_translations=value)
