import logging
import math
from uuid import UUID

from django.http import HttpResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth.permissions import HasProfile, is_firebase_admin
from apps.audit import services as audit
from apps.uploads.media import r2_media_service
from apps.core.swagger.error_responses import (
    ERROR_400_INVALID_PARAMS,
    ERROR_401_UNAUTHORIZED,
    ERROR_403_NOT_MEDIA_OWNER,
    ERROR_404_MEDIA_NOT_FOUND,
    ERROR_404_REFUGI_NOT_FOUND,
    ERROR_500_INTERNAL_ERROR,
)
from apps.core.swagger.examples import (
    EXAMPLE_REFUGI_COLOMERS_DETAILED,
    EXAMPLE_REFUGI_MEDIA_LIST,
    EXAMPLE_REFUGI_SEARCH_RESPONSE,
)

from apps.core.errors import not_found, server_error

from . import catalog, elevation, selectors, services
from .serializers import (
    RefugeMapResponseSerializer,
    RefugeMediaDeleteResponseSerializer,
    RefugeMediaListResponseSerializer,
    RefugiSearchFiltersSerializer,
    RefugiSearchResponseSerializer,
    RefugiSerializer,
    media_to_dict,
    row_to_dict,
)
from .translations import LANGUAGES, request_language, vary_on_language

logger = logging.getLogger(__name__)

_language_param = openapi.Parameter(
    'Accept-Language', openapi.IN_HEADER, required=False, type=openapi.TYPE_STRING,
    description=f"Idioma de `description` ({', '.join(LANGUAGES)}); sense traducció, el text original")


def _viewer(request):
    user = getattr(request, 'user', None)
    authenticated = bool(user and getattr(user, 'is_authenticated', False))
    return (authenticated, getattr(request, 'user_uid', None) if authenticated else None,
            authenticated and is_firebase_admin(request))


def _with_urls(media):
    if not media:
        return []
    presign = r2_media_service.presigner()
    return [media_to_dict(item, presign) for item in media]


def _is_whole_catalog(request, filters):
    """Tots els refugis, o tots els que tenen altitud, en el JSON compacte que demana l'app."""
    active = {name: value for name, value in filters.items() if value not in ('', [], None)}
    return active in ({}, {'altitude_min': 0}) and request.accepted_media_type == 'application/json'


ERR_MAP = 'Error de base de dades en obtenir el mapa de refugis'
ERR_SEARCH = 'Error de base de dades en cercar refugis'
ERR_DETAIL = 'Error de base de dades en obtenir el refugi'
ERR_MEDIA_DB = 'Error de base de dades en obtenir els mitjans del refugi'
ERR_PRESIGN = 'Error en generar la URL de la imatge'
ERR_R2_DELETE = 'Error en esborrar el fitxer a R2'
ERR_DELETE = 'Error de base de dades en esborrar el mitjà'
ERR_ELEVATION = "Error en obtenir l'altitud del proveïdor extern"


class RefugeCollectionAPIView(APIView):
    permission_classes = [AllowAny]

    @swagger_auto_schema(
        tags=['Refuges'],
        operation_description=(
            "Obté una llista de refugis amb filtres opcionals. "
            "\n- Sense filtres: coordenades de tots els refugis. "
            "\n- Amb `all=1`: tots els refugis complets, també els que no tenen altitud. "
            "\n- Amb filtres: els refugis complets que els compleixen. "
            "\n- `name` cerca (parcial, sense accents ni majúscules) pel nom i l'àlies; "
            "`type` i `condition` accepten diversos valors separats per comes. "
            "\n\n**Autenticació:** opcional. Amb token, la resposta inclou `images_metadata` "
            "(com a molt, la foto més recent) i, per als admins, `visitors`."
        ),
        manual_parameters=[
            _language_param,
            openapi.Parameter('all', openapi.IN_QUERY, description='Tots els refugis complets en una sola petició',
                              type=openapi.TYPE_STRING, enum=['1'], required=False),
            openapi.Parameter('name', openapi.IN_QUERY, description='Nom del refugi (cerca parcial)',
                              type=openapi.TYPE_STRING, required=False),
            openapi.Parameter('type', openapi.IN_QUERY, description='Tipus de refugi (separats per comes)',
                              type=openapi.TYPE_ARRAY,
                              items=openapi.Items(type=openapi.TYPE_STRING),
                              required=False),
            openapi.Parameter('condition', openapi.IN_QUERY,
                              description='Condició (separades per comes). 0: pobre, 1: correcte, 2: bé, 3: excel·lent.',
                              type=openapi.TYPE_ARRAY,
                              items=openapi.Items(type=openapi.TYPE_STRING, enum=['0', '1', '2', '3']),
                              required=False),
            openapi.Parameter('altitude_min', openapi.IN_QUERY, description='Altitud mínima (m)',
                              type=openapi.TYPE_INTEGER, required=False),
            openapi.Parameter('altitude_max', openapi.IN_QUERY, description='Altitud màxima (m)',
                              type=openapi.TYPE_INTEGER, required=False),
            openapi.Parameter('places_min', openapi.IN_QUERY, description='Places mínimes',
                              type=openapi.TYPE_INTEGER, required=False),
            openapi.Parameter('places_max', openapi.IN_QUERY, description='Places màximes',
                              type=openapi.TYPE_INTEGER, required=False),
        ],
        responses={
            200: openapi.Response(description='Llista de refugis o de coordenades',
                                  schema=RefugiSearchResponseSerializer,
                                  examples={'application/json': EXAMPLE_REFUGI_SEARCH_RESPONSE}),
            400: ERROR_400_INVALID_PARAMS,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    def get(self, request):
        filters_serializer = RefugiSearchFiltersSerializer(data=request.GET)
        try:
            if not filters_serializer.is_valid():
                return Response({'error': 'Invalid query parameters', 'details': filters_serializer.errors},
                                status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            return server_error(ERR_SEARCH, exc, logger=logger)
        filters = filters_serializer.validated_data
        if request.GET.get('all') != '1' and not selectors.has_active_filters(filters):
            try:
                rows = selectors.list_map_points()
            except Exception as exc:
                return server_error(ERR_MAP, exc, logger=logger)
            points = [{'id': str(p['id']), 'name': p['name'], 'coord': {'lat': p['lat'], 'long': p['lng']},
                       'geohash': p['geohash']} for p in rows]
            return Response(RefugeMapResponseSerializer({'count': len(points), 'results': points}).data)

        authenticated, uid, admin = _viewer(request)
        language = request_language(request)
        from_memory = not admin and _is_whole_catalog(request, filters)
        try:
            if from_memory:
                refuges = catalog.public_refuges(language)
                if filters.get('altitude_min') is not None:
                    refuges = [refuge for refuge in refuges if refuge.altitude is not None]
            else:
                refuges = selectors.search_refuges(filters, language)
            covers = selectors.covers_by_refuge(filters, refuges, uid, admin) if authenticated else {}
            visitors = selectors.get_visitor_uids_by_refuge([row.pk_text for row in refuges]) if admin else {}
        except Exception as exc:
            return server_error(ERR_SEARCH, exc, logger=logger)
        try:
            covers = {pk: [media] for pk, media in zip(covers, _with_urls(covers.values()))}
        except Exception as exc:
            return server_error(ERR_PRESIGN, exc, logger=logger)
        if from_memory:
            return vary_on_language(HttpResponse(catalog.render_list(refuges, covers if authenticated else None),
                                                 content_type='application/json'))
        results = [row_to_dict(row, media=covers.get(row.pk_text, []) if authenticated else None,
                               visitors=visitors.get(UUID(row.pk_text), []) if admin else None)
                   for row in refuges]
        return vary_on_language(Response({'count': len(results), 'results': results}))


class RefugeDetailAPIView(APIView):
    permission_classes = [AllowAny]

    @swagger_auto_schema(
        tags=['Refuges'],
        operation_description=(
            "Obté els detalls complets d'un refugi per ID. "
            "\n\n**Autenticació:** opcional. Amb token, la resposta inclou `images_metadata` (i `visitors` per als admins)."
        ),
        manual_parameters=[_language_param,
                           openapi.Parameter('id', openapi.IN_PATH, description='Identificador del refugi (UUID)',
                                             type=openapi.TYPE_STRING, required=True)],
        responses={
            200: openapi.Response(description='Detalls del refugi', schema=RefugiSerializer,
                                  examples={'application/json': EXAMPLE_REFUGI_COLOMERS_DETAILED}),
            404: ERROR_404_REFUGI_NOT_FOUND,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    def get(self, request, id):
        try:
            refuge = selectors.get_refuge_row(id, request_language(request))
        except Exception as exc:
            return server_error(ERR_DETAIL, exc, logger=logger)
        if refuge is None:
            return not_found('Refugi not found')
        authenticated, uid, admin = _viewer(request)
        try:
            visitors = selectors.get_visitor_uids(refuge.pk_text) if admin else None
        except Exception as exc:
            return server_error(ERR_DETAIL, exc, logger=logger)
        media = None
        if authenticated:
            try:
                rows = selectors.get_refuge_media(refuge.pk_text, uid, admin)
            except Exception as exc:
                return server_error(ERR_MEDIA_DB, exc, logger=logger)
            try:
                media = _with_urls(rows)
            except Exception as exc:
                return server_error(ERR_PRESIGN, exc, logger=logger)
        return vary_on_language(Response(row_to_dict(refuge, media=media, visitors=visitors)))


class RefugeElevationAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile]

    @swagger_auto_schema(
        tags=['Refuges'],
        operation_description=(
            "Retorna l'altitud en metres d'unes coordenades (`elevation` és `null` si el proveïdor no en té). "
            "El servidor consulta Open-Elevation (o Open-Meteo, si falla) perquè el client no exposi la seva IP a tercers. "
            "Requereix autenticació."
        ),
        manual_parameters=[
            openapi.Parameter('lat', openapi.IN_QUERY, type=openapi.TYPE_NUMBER, required=True),
            openapi.Parameter('lng', openapi.IN_QUERY, type=openapi.TYPE_NUMBER, required=True),
        ],
        responses={200: openapi.Response(description='Altitud'), 400: 'Coordenades invàlides',
                   401: ERROR_401_UNAUTHORIZED, 500: ERROR_500_INTERNAL_ERROR},
    )
    def get(self, request):
        try:
            lat, lng = float(request.query_params['lat']), float(request.query_params['lng'])
        except (KeyError, ValueError):
            return Response({'error': 'lat i lng han de ser números'}, status=status.HTTP_400_BAD_REQUEST)
        if not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
            return Response({'error': 'lat o lng fora de rang'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            value = elevation.get_elevation(lat, lng)
        except elevation.ElevationUnavailable as exc:
            return server_error(ERR_ELEVATION, exc, logger=logger)
        return Response({'elevation': value})


class RefugeMediaListAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile]

    @swagger_auto_schema(
        tags=['Refuge Media'],
        operation_description=(
            "Obté els mitjans (imatges i vídeos) d'un refugi amb URLs prefirmades, en forma MediaItem. "
            "Els mitjans ocults o retirats només els veuen el seu autor i els admins. Requereix autenticació."
        ),
        manual_parameters=[openapi.Parameter('id', openapi.IN_PATH, description='ID del refugi',
                                             type=openapi.TYPE_STRING, required=True)],
        responses={
            200: openapi.Response(description='Llista de mitjans', schema=RefugeMediaListResponseSerializer,
                                  examples={'application/json': EXAMPLE_REFUGI_MEDIA_LIST}),
            401: ERROR_401_UNAUTHORIZED,
            404: ERROR_404_REFUGI_NOT_FOUND,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    def get(self, request, id):
        _, uid, admin = _viewer(request)
        try:
            if not selectors.refuge_exists(id):
                return not_found('Refugi not found')
            rows = selectors.get_refuge_media(id, uid, admin)
        except Exception as exc:
            return server_error(ERR_MEDIA_DB, exc, logger=logger)
        try:
            media = _with_urls(rows)
        except Exception as exc:
            return server_error(ERR_PRESIGN, exc, logger=logger)
        audit.audit_log_service.log(uid, audit.ACTION_MEDIA_LIST, 'refuge', str(id), {'count': len(media)})
        return Response({'media': media})


class RefugeMediaDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile]

    @swagger_auto_schema(
        tags=['Refuge Media'],
        operation_description=(
            "Elimina un mitjà d'un refugi (fila i fitxer a R2). Requereix autenticació i ser l'autor del mitjà "
            "o administrador. Si R2 no pot esborrar el fitxer, la fila es conserva (500)."
        ),
        manual_parameters=[
            openapi.Parameter('id', openapi.IN_PATH, description='ID del refugi', type=openapi.TYPE_STRING,
                              required=True),
            openapi.Parameter('key', openapi.IN_PATH, description='Clau del mitjà (path complet a R2)',
                              type=openapi.TYPE_STRING, required=True),
        ],
        responses={
            200: openapi.Response(description='Mitjà eliminat', schema=RefugeMediaDeleteResponseSerializer),
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_NOT_MEDIA_OWNER,
            404: ERROR_404_MEDIA_NOT_FOUND,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    def delete(self, request, id, key):
        _, uid, admin = _viewer(request)
        try:
            services.delete_media(refuge_id=id, key=key, actor_uid=uid, is_admin=admin)
        except services.MediaForbidden as exc:
            return Response({'error': str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except services.MediaNotFound as exc:
            return not_found(str(exc))
        except services.MediaStorageError as exc:
            return server_error(ERR_R2_DELETE, exc, logger=logger)
        except Exception as exc:
            return server_error(ERR_DELETE, exc, logger=logger)
        return Response({'success': True, 'message': 'Mitjà eliminat correctament', 'key': key})
