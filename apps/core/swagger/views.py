"""Vistes de la documentació de l'API (`/swagger/`, `/redoc/`, `/swagger.json`, `/swagger.yaml`)."""
from functools import lru_cache

from django.http import HttpResponse
from drf_yasg import openapi
from drf_yasg.renderers import _SpecRenderer
from drf_yasg.views import get_schema_view
from rest_framework import permissions

API_INFO = openapi.Info(
    title="Refugis Lliures API",
    default_version='v1',
    description="API per a la gestió de refugis de muntanya i usuaris. Els endpoints d'usuaris requereixen "
                "autenticació amb token JWT de Firebase.",
    terms_of_service="https://www.google.com/policies/terms/",
    contact=openapi.Contact(email="contact@refugislliures.local"),
    license=openapi.License(name="BSD License"),
)


@lru_cache(maxsize=None)
def _spec(renderer_class):
    """
    L'esquema en el format del renderer, generat un sol cop per procés: costa 100-200 ms de CPU i és públic.
    Sense petició no hi ha `host` ni `schemes`: per OpenAPI, són els de la URL d'on s'ha baixat el document.
    """
    schema = SchemaView.generator_class(API_INFO).get_schema(request=None, public=True)
    return renderer_class().render(schema)


class SchemaView(get_schema_view(API_INFO, public=True, permission_classes=(permissions.AllowAny,))):
    # La memòria cau de drf-yasg (`cache_timeout`) no serveix: la clau inclou la query i les capçaleres del client.
    def get(self, request, version='', format=None):
        renderer = request.accepted_renderer
        if isinstance(renderer, _SpecRenderer):
            return HttpResponse(_spec(type(renderer)),
                                content_type=f'{renderer.media_type}; charset={renderer.charset}')
        return super().get(request, version, format)            # la pàgina HTML, sense l'esquema
