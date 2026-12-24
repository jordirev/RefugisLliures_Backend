"""
`/swagger/` i `/redoc/` han de poder generar l'esquema OpenAPI sencer.

drf-yasg falla (500) si dos serializers diferents comparteixen nom (`ref_name` implícit), cosa que passa fàcilment
mentre un serializer té àlies o subclasses buides (cas d'un àlies buit de `MediaItemSerializer`, ja eliminat). Aquest test
genera l'esquema sense BD, de manera que la CI ho detecta. Servit per HTTP, es genera un sol cop per procés.
"""
from unittest.mock import patch

import pytest
from drf_yasg import openapi
from drf_yasg.generators import OpenAPISchemaGenerator

from apps.core.swagger.views import _spec


def needs_db(test):
    return pytest.mark.db_infra(pytest.mark.django_db(test))


def test_l_esquema_openapi_es_genera_sencer():
    generator = OpenAPISchemaGenerator(openapi.Info(title='Refugis Lliures API', default_version='v1'))
    schema = generator.get_schema(request=None, public=True)
    assert '/refuges/' in schema['paths']
    assert schema['definitions']


@needs_db
@pytest.mark.parametrize('path, kind', [
    ('/swagger.json', 'application/json'), ('/swagger.yaml', 'application/yaml'),
    ('/swagger/?format=openapi', 'application/openapi+json'), ('/redoc/?format=openapi', 'application/openapi+json'),
])
def test_l_esquema_es_genera_un_sol_cop_per_format(client, path, kind):
    _spec.cache_clear()
    separator = '&' if '?' in path else '?'
    with patch.object(OpenAPISchemaGenerator, 'get_schema', autospec=True,
                      side_effect=OpenAPISchemaGenerator.get_schema) as get_schema:
        responses = [client.get(f'{path}{separator}n={n}', HTTP_COOKIE=f'n={n}', HTTP_ACCEPT_LANGUAGE=f'x{n}')
                     for n in range(3)]
    assert get_schema.call_count == 1
    assert {(r.status_code, r['Content-Type'], r.content) for r in responses} == {
        (200, f'{kind}; charset=utf-8', responses[0].content)}


@needs_db
def test_les_pagines_html_no_generen_l_esquema(client):
    with patch.object(OpenAPISchemaGenerator, 'get_endpoints', autospec=True,
                      side_effect=OpenAPISchemaGenerator.get_endpoints) as get_endpoints:
        for path in ('/swagger/', '/redoc/'):
            response = client.get(path)
            assert response.status_code == 200 and response['Content-Type'].startswith('text/html')
    assert all(call.args[0]._gen.patterns == [] for call in get_endpoints.call_args_list)


@needs_db
def test_l_esquema_servit_te_les_rutes_i_no_porta_el_host_del_client(client):
    _spec.cache_clear()
    schema = client.get('/swagger.json', HTTP_HOST='testserver').json()
    assert schema['basePath'] == '/api' and '/refuges/' in schema['paths']
    assert 'host' not in schema and 'schemes' not in schema
