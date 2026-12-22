"""Política de permisos: el valor per defecte és tancat i cada vista de l'URLconf declara la seva."""
import pytest
from django.urls import URLPattern, get_resolver
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

pytestmark = pytest.mark.unit


def _api_views(patterns):
    for p in patterns:
        if not isinstance(p, URLPattern):
            yield from _api_views(p.url_patterns)
        elif issubclass(getattr(p.callback, 'cls', object), APIView):
            yield p.callback.cls


def _declares_policy(cls):
    own = cls.__mro__[:cls.__mro__.index(APIView)]
    return any(attr in vars(c) for c in own for attr in ('permission_classes', 'get_permissions'))


def test_una_vista_sense_permission_classes_exigeix_autenticacio():
    assert APIView.permission_classes == [IsAuthenticated]


def test_totes_les_vistes_declaren_els_permisos():
    views = set(_api_views(get_resolver().url_patterns))
    assert views
    assert not [c.__name__ for c in views if not _declares_policy(c)]
