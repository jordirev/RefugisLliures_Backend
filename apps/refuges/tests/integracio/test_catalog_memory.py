from unittest.mock import patch

import pytest
from django.db import DatabaseError, connection, transaction

from apps.experiences.models import Experience
from apps.core.rls import system_context
from apps.refuges import catalog
from apps.refuges.models import Refuge, RefugeAmenities, RefugeLink
from apps.refuges.tests.helpers import (
    QueryCounter, admin_claims, api_get, as_owner, make_media, make_refuge, make_user, user_claims)
from apps.refuges.translations import LANGUAGES, translation_hashes

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration]

URL = '/api/refuges/'
ALL = f'{URL}?all=1'


@pytest.fixture(autouse=True)
def empty_memory(settings):
    settings.RATE_LIMIT_ENABLED = False
    catalog._memory.clear()
    yield
    catalog._memory.clear()


@pytest.fixture
def refuges():
    make_user('u1')
    text = 'Cabane \u2028 « é »'
    first = make_refuge('A', altitude=1000, places=4, description=text, links=['https://x.org/1'], amenities={'eau': True},
                        description_translations={lang: f'{text} {lang}' for lang in LANGUAGES[1:]},
                        description_translation_hashes=translation_hashes(text, LANGUAGES))
    second = make_refuge('B', lat=43)
    make_media(first, 'u1', key='k/pública.webp', thumb_key='k/t\u2028.webp')
    make_media(second, 'u1', key='k/privada.webp', status='hidden_pending_review')
    return first, second


def without_memory(client, path, claims=None, **extra):
    with patch('apps.refuges.views._is_whole_catalog', return_value=False):
        return api_get(client, path, claims, **extra)


def queries(client, path=ALL, claims=None):
    with QueryCounter() as q:
        response = api_get(client, path, claims)
    assert response.status_code == 200
    return q.count


def test_la_segona_lectura_nomes_demana_l_empremta_i_les_portades(client, refuges):
    assert queries(client) == 3
    assert queries(client) == queries(client, f'{URL}?altitude_min=0') == 1
    assert queries(client, claims=user_claims('u2')) == 2


@pytest.mark.parametrize('query', ['all=1', 'altitude_min=0', 'all=1&altitude_min=0&name=&type='])
def test_es_identica_a_la_resposta_sense_memoria(client, refuges, query):
    path = f'{URL}?{query}'
    for language in LANGUAGES:
        for claims in (None, user_claims('u1'), user_claims('u2'), admin_claims()):
            expected = without_memory(client, path, claims, HTTP_ACCEPT_LANGUAGE=language)
            for _ in range(2):
                response = api_get(client, path, claims, HTTP_ACCEPT_LANGUAGE=language)
                assert response.content == expected.content
                assert response.headers == expected.headers


@pytest.mark.parametrize('accept', ['text/html', 'application/json; indent=2', '*/*', 'application/*'])
def test_respecta_el_format_demanat(client, refuges, accept):
    expected = without_memory(client, ALL, HTTP_ACCEPT=accept)
    response = api_get(client, ALL, HTTP_ACCEPT=accept)
    assert response.headers['Content-Type'] == expected.headers['Content-Type']
    if 'html' not in accept:
        assert response.content == expected.content


def test_la_foto_privada_nomes_la_veu_qui_l_ha_fet(client, refuges):
    def keys(claims):
        return [m['key'] for r in api_get(client, ALL, claims).json()['results'] for m in r['images_metadata']]
    for _ in range(2):
        assert keys(user_claims('u1')) == ['k/pública.webp', 'k/privada.webp']
        assert keys(user_claims('u2')) == ['k/pública.webp']
        assert 'images_metadata' not in api_get(client, ALL).json()['results'][0]


def test_no_desa_res_de_cap_usuari_ni_signat(client, refuges):
    for claims in (user_claims('u1'), admin_claims(), None):
        api_get(client, ALL, claims)
    stored = b''.join(refuge.json_start for entry in catalog._memory.values() for refuge in entry.refuges)
    assert stored and not [word for word in (b'images_metadata', b'visitors', b'sig=', b'u1', b'.webp') if word in stored]


def _experience(first):
    with system_context():
        Experience.objects.create(refuge=first, creator_id='u1', comment='x', condition=3)


CHANGES = {
    'nom': lambda a: Refuge.objects.filter(pk=a.pk).update(name='Nou'),
    'traducció': lambda a: Refuge.objects.filter(pk=a.pk).update(description_translations={'ca': 'Nova'}),
    'hash': lambda a: Refuge.objects.filter(pk=a.pk).update(description_translation_hashes={}),
    'servei': lambda a: RefugeAmenities.objects.filter(pk=a.pk).update(eau=False),
    'sense serveis': lambda a: RefugeAmenities.objects.filter(pk=a.pk).delete(),
    'enllaç canviat': lambda a: RefugeLink.objects.filter(refuge=a).update(url='https://x.org/2'),
    'enllaç nou': lambda a: RefugeLink.objects.create(refuge=a, position=1, url='https://x.org/3'),
    'enllaç esborrat': lambda a: RefugeLink.objects.filter(refuge=a).delete(),
    'refugi esborrat': lambda a: Refuge.objects.filter(pk=a.pk)._raw_delete('default'),
}


@pytest.mark.parametrize('change', CHANGES)
def test_qualsevol_canvi_es_veu_a_la_peticio_seguent(client, refuges, change):
    before = api_get(client, ALL, HTTP_ACCEPT_LANGUAGE='ca').content
    with as_owner():
        CHANGES[change](refuges[0])
    after = api_get(client, ALL, HTTP_ACCEPT_LANGUAGE='ca').content
    assert after == without_memory(client, ALL, HTTP_ACCEPT_LANGUAGE='ca').content != before


def test_un_refugi_nou_i_la_mitjana_de_condicio_es_veuen_de_seguida(client, refuges):
    api_get(client, ALL)
    make_refuge('C')
    _experience(refuges[0])
    results = api_get(client, ALL).json()['results']
    assert [(r['name'], r['condition']) for r in results] == [('A', 3), ('B', None), ('C', None)]


def test_desfer_un_canvi_torna_les_dades_d_abans(client, refuges):
    before = api_get(client, ALL).content
    with pytest.raises(ZeroDivisionError), transaction.atomic():
        with as_owner():
            Refuge.objects.update(name='Nou')
        assert b'"Nou"' in api_get(client, ALL).content
        raise ZeroDivisionError
    assert api_get(client, ALL).content == before


def test_dos_canvis_seguits_del_mateix_valor_tambe_canvien_l_empremta(refuges):
    seen = {catalog.fingerprint()}
    for name in ('X', 'A', 'X', 'A'):
        with as_owner():
            Refuge.objects.filter(pk=refuges[0].pk).update(name=name)
        seen.add(catalog.fingerprint())
    assert len(seen) == 5


def test_si_el_cataleg_canvia_mentre_es_llegeix_no_es_desa(client, refuges):
    with patch.object(catalog, 'fingerprint', side_effect=['abans', 'després']):
        assert api_get(client, ALL).json()['count'] == 2
    assert not catalog._memory


def test_un_reinici_de_la_bd_buida_la_memoria(refuges):
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_postmaster_start_time()::text')
        assert cursor.fetchone()[0] in catalog.fingerprint()


def test_un_error_de_bd_a_l_empremta_es_un_500_amb_id(client, refuges):
    with patch.object(catalog, 'fingerprint', side_effect=DatabaseError('secret')):
        response = api_get(client, ALL)
    assert response.status_code == 500 and set(response.json()) == {'error', 'error_id'}
    assert response.json()['error'] == 'Error de base de dades en cercar refugis'
