import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.gis.geos import Point
from rest_framework.renderers import JSONRenderer

from apps.accounts.models import VisitedRefuge
from apps.core import rate_limit
from apps.core.rls import rls_context, system_context
from apps.refuges import selectors
from apps.refuges.models import Refuge
from apps.refuges.serializers import (
    RefugeMediaListResponseSerializer, RefugiSerializer, media_to_dict, refuge_to_dict)
from apps.refuges.tests.helpers import (
    T0, QueryCounter, admin_claims, api_get, as_owner, make_media, make_refuge, make_user, user_claims)
from apps.refuges.translations import LANGUAGES, translation_hashes

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration]

URL = '/api/refuges/'
FILTERS = {'altitude_min=0': {'altitude_min': 0}, 'places_max=5': {'places_max': 5}, 'name=refugi': {'name': 'refugi'},
           'type=orri': {'type': ['orri']}, 'condition=2': {'condition': [2]},
           'name=refugi&altitude_max=1500&places_min=1': {'name': 'refugi', 'altitude_max': 1500, 'places_min': 1}}
VIEWERS = {'anònim': None, 'autor': user_claims('u1'), 'altre': user_claims('u2'), 'admin': admin_claims()}


@pytest.fixture
def catalog():
    make_user('u1')
    make_user('u2')
    text = 'Cabane « dé "berger" »\n\t\\ \u2028 🏔️ </script>\x7f\x01'
    texts = {lang: f'{text} {lang}' for lang in LANGUAGES[1:]}
    full = dict(description=text, description_translations=texts,
                description_translation_hashes=translation_hashes(text, LANGUAGES), region='Ariège', departement='É"',
                modified_at='2024-05-17', places=5, altitude=1200, type='orri', condition=1.5,
                num_contributed_conditions=1, amenities={'eau': True, 'lits': True})
    refuges = [
        make_refuge('Refugi complet', links=['https://x.org/b?a=1&c=é', 'https://x.org/a'], **full),
        make_refuge('Refugi buit', lat=43.0, long=-1.0),
        make_refuge('Refugi negatiu', lat=42.123456789012345, long=-0.000012345, altitude=0, places=0, condition=2.5,
                    num_contributed_conditions=1),
        make_refuge('Refugi editat', **{**full, 'description': 'Text nou'}),
        make_refuge('Refugi sense hash', **{**full, 'description_translation_hashes': {}}),
        make_refuge('Refugi amb traducció buida', **{**full, 'description_translations': {'ca': '', 'fr': 'estrany'}}),
        make_refuge('Refugi sense text', **{**full, 'description': '',
                                            'description_translation_hashes': translation_hashes('x', LANGUAGES)}),
        make_refuge('Refugi repetit', altitude=1), make_refuge('Refugi repetit', altitude=1)]
    with as_owner():
        refuges.append(Refuge.objects.create(name='Refugi sense serveis', altitude=3, coord=Point(1, 42, srid=4326)))
    for i, refuge in enumerate(refuges[:6]):
        make_media(refuge, 'u1', key=f'k/{i}/visible é.webp', minutes=1, thumb_key=f'k/{i}/t.webp', width=8, height=6,
                   blurhash='LE"HV', taken_at=T0 - timedelta(days=200))
        if i % 2:
            make_media(refuge, 'u1', key=f'k/{i}/oculta.webp', minutes=2, status='hidden_pending_review')
            make_media(refuge, 'u2', key=f'k/{i}/retirada.webp', minutes=3, status='removed')
        make_media(refuge, 'u2', key=f'k/{i}/video.mp4', minutes=9, media_type='video', content_type='video/mp4')
    make_media(refuges[7], 'u1', key='k/7/privada.webp', status='hidden_pending_review',
               external_source_url='https://www.pyrenees-refuges.com/a?b=1&c=<é>')
    with system_context():
        for uid in ('u2', 'u1'):
            VisitedRefuge.objects.create(user_id=uid, refuge=refuges[0])
    return refuges


def presign(key):
    return f'https://r2.test/{key}?sig=1'


def refuge_from_models(pk, language, claims, covers_only):
    uid, admin = (claims or {}).get('uid'), (claims or {}).get('role') == 'admin'
    media = selectors.ordered_media(uid, admin).filter(refuge_id=pk)
    if covers_only:
        media = media.filter(media_type='image')[:1]
    data = refuge_to_dict(selectors.get_refuge(pk), language=language,
                          media=[media_to_dict(m, presign) for m in media] if claims else None,
                          visitors=selectors.get_visitor_uids(pk) if admin else None)
    return RefugiSerializer(data, context={'is_authenticated': bool(claims)}).data


def context_of(claims):
    return rls_context(uid=(claims or {}).get('uid'), is_admin=(claims or {}).get('role') == 'admin')


def body_from_models(filters, language, claims):
    with context_of(claims):
        results = [refuge_from_models(pk, language, claims, covers_only=True)
                   for pk in selectors.search_queryset(filters).values_list('pk', flat=True)]
    return JSONRenderer().render({'count': len(results), 'results': results})


@pytest.mark.parametrize('viewer', VIEWERS)
@pytest.mark.parametrize('query', FILTERS)
def test_la_llista_es_identica_byte_a_byte_a_la_dels_models(client, catalog, monkeypatch, viewer, query):
    monkeypatch.setattr(selectors, 'MAX_IDS_IN_QUERY', 3)
    for language in LANGUAGES:
        response = api_get(client, f'{URL}?{query}', VIEWERS[viewer], HTTP_ACCEPT_LANGUAGE=language)
        assert response.content == body_from_models(FILTERS[query], language, VIEWERS[viewer]), language
        assert json.loads(response.content)['count'] > 0


def test_la_bd_nomes_envia_la_descripcio_de_l_idioma_demanat(catalog):
    with QueryCounter() as q:
        rows = selectors.search_refuges({'name': 'Refugi complet'}, 'ca')
    assert q.count == 1 and rows[0].description_in.endswith(' ca')
    assert 'description_translations' not in rows[0]._fields and not any(isinstance(v, dict) for v in rows[0])


@pytest.mark.parametrize('max_ids', [0, 100], ids=['repetint la cerca', 'pels ids'])
def test_les_portades_nomes_son_dels_refugis_trobats(catalog, monkeypatch, max_ids):
    monkeypatch.setattr(selectors, 'MAX_IDS_IN_QUERY', max_ids)
    filters = {'altitude_min': 1200}
    with rls_context(uid='u2'):
        rows = selectors.search_refuges(filters)
        with QueryCounter() as q:
            covers = selectors.covers_by_refuge(filters, rows, 'u2', False)
    assert q.count == 1 and {row.pk_text for row in rows} > covers.keys() and str(catalog[2].pk) not in covers
    assert covers[str(catalog[0].pk)].key == 'k/0/visible é.webp'


def test_una_cerca_sense_resultats_no_demana_portades(client, catalog):
    with QueryCounter() as q:
        response = api_get(client, f'{URL}?places_min=9999', user_claims('u1'))
    assert response.content == b'{"count":0,"results":[]}' and q.count == 1


@pytest.mark.parametrize('viewer', VIEWERS)
def test_all_dona_tots_els_refugis_complets_tambe_sense_altitud(client, catalog, viewer):
    response = api_get(client, f'{URL}?all=1', VIEWERS[viewer], HTTP_ACCEPT_LANGUAGE='ca')
    assert response.content == body_from_models({}, 'ca', VIEWERS[viewer])
    results = response.json()['results']
    assert [r['id'] for r in results] == [p['id'] for p in api_get(client, URL).json()['results']]
    assert len(results) == len(catalog) and any(r['altitude'] is None for r in results)
    assert 'Accept-Language' in response['Vary']


@pytest.mark.parametrize('claims, queries', [(None, 1), (user_claims('u2'), 2)])
def test_all_no_fa_mes_consultes_que_una_cerca(client, catalog, claims, queries):
    with QueryCounter() as q:
        assert api_get(client, f'{URL}?all=1', claims).status_code == 200
    assert q.count == queries


def test_all_amb_filtres_es_la_cerca_de_sempre(client, catalog):
    for query in FILTERS:
        assert api_get(client, f'{URL}?all=1&{query}').content == api_get(client, f'{URL}?{query}').content


@pytest.mark.parametrize('query', ['all=0', 'all=', 'all=true', 'all=x', 'ALL=1'])
def test_qualsevol_altre_valor_dona_els_punts_del_mapa(client, catalog, query):
    assert api_get(client, f'{URL}?{query}').content == api_get(client, URL).content


def test_all_compta_al_mateix_limit_que_la_llista_completa(client, catalog, settings):
    settings.RATE_LIMIT_ENABLED = True
    capacity = rate_limit.BUCKETS['catalog'].capacity
    statuses = [api_get(client, f'{URL}?{query}', user_claims('u2')).status_code
                for query in ['all=1', 'altitude_min=0'] * (capacity // 2) + ['all=1', 'altitude_min=0']]
    assert statuses == [200] * capacity + [429, 429]


@pytest.mark.parametrize('viewer', VIEWERS)
def test_la_fitxa_es_identica_byte_a_byte_a_la_dels_models(client, catalog, viewer):
    claims = VIEWERS[viewer]
    for refuge in catalog:
        for language in LANGUAGES:
            response = api_get(client, f'{URL}{refuge.pk}/', claims, HTTP_ACCEPT_LANGUAGE=language)
            with context_of(claims):
                expected = refuge_from_models(refuge.pk, language, claims, covers_only=False)
            assert response.content == JSONRenderer().render(expected), (refuge.name, language)


@pytest.mark.parametrize('viewer', ['autor', 'altre', 'admin'])
def test_els_mitjans_son_identics_byte_a_byte_als_del_serialitzador(client, catalog, viewer):
    claims = VIEWERS[viewer]
    for refuge in catalog:
        response = api_get(client, f'{URL}{refuge.pk}/media/', claims)
        with context_of(claims):
            media = [media_to_dict(m, presign) for m in
                     selectors.ordered_media(claims['uid'], viewer == 'admin').filter(refuge_id=refuge.pk)]
        assert response.content == JSONRenderer().render(RefugeMediaListResponseSerializer({'media': media}).data)


def test_sense_fotos_no_cal_configuracio_d_r2(client, catalog):
    with patch('apps.refuges.views.r2_media_service.presigner', side_effect=ValueError):
        for path in (f'{URL}{catalog[8].pk}/', f'{URL}{catalog[8].pk}/media/', f'{URL}?name=repetit&altitude_max=1'):
            assert api_get(client, path, user_claims('u2')).status_code == 200
