import logging

from django.db import transaction
from django.utils.decorators import method_decorator
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth.permissions import HasProfile, IsSameUser, coded_error
from apps.uploads.media import r2_media_service
from apps.core.swagger.error_responses import (
    ERROR_400_INVALID_DATA,
    ERROR_401_UNAUTHORIZED,
    ERROR_403_FORBIDDEN,
    ERROR_403_UNDERAGE,
    ERROR_404_AVATAR_NOT_FOUND,
    ERROR_404_USER_NOT_FOUND,
    ERROR_404_USER_OR_REFUGI,
    ERROR_409_USER_EXISTS,
    ERROR_500_INTERNAL_ERROR,
    SUCCESS_204_NO_CONTENT,
)
from apps.core.swagger.examples import (
    EXAMPLE_AGE_CONFIRMATION_REQUEST,
    EXAMPLE_USER_BASIC,
    EXAMPLE_USER_CREATE_REQUEST,
    EXAMPLE_USER_UPDATE_REQUEST,
    EXAMPLE_USER_UPDATED,
    EXAMPLE_USER_WITH_DATA,
)
from apps.core.errors import invalid_data, not_found, server_error
from apps.core.timezone_utils import isoformat_madrid

from . import data_export, selectors, services
from .serializers import (
    AgeConfirmationSerializer,
    PublicUserListSerializer,
    RefugeIdSerializer,
    UserCreateSerializer,
    UserLookupSerializer,
    UserRefugeInfoSerializer,
    UserRefugeListSerializer,
    UserSerializer,
    UserUpdateSerializer,
    VisitedRefugeInfoSerializer,
    VisitedRefugeListSerializer,
    VisitedRefugeSerializer,
    own_profile_to_dict,
    public_profile_to_dict,
    refuge_summary_to_dict,
)

logger = logging.getLogger(__name__)

UNDERAGE_MESSAGE = "Cal tenir 16 anys o més per utilitzar l'aplicació"
ACCOUNT_NOT_FOUND_MESSAGE = "El compte de Firebase d'aquest token ja no existeix"
PROTECTED_ACCOUNT_MESSAGE = "Aquest compte està protegit i no es pot eliminar"
NOT_AUTHENTICATED = {'error': 'No autenticat', 'message': "UID no trobat al token d'autenticació"}

ERR_PROFILE_DB = "Error de base de dades en obtenir l'usuari"
ERR_LOOKUP_DB = 'Error de base de dades en obtenir els usuaris'
ERR_COUNTS = "Error de base de dades en obtenir els comptadors de l'usuari"
ERR_PRESIGN = "Error en generar la URL de l'avatar"
ERR_CREATE = "Error de base de dades en crear l'usuari"
ERR_UPDATE = "Error de base de dades en actualitzar l'usuari"
ERR_DELETE_USER = "Error en esborrar l'usuari"
ERR_AVATAR_R2 = "Error en esborrar l'avatar a R2"
ERR_AVATAR_DB = "Error de base de dades en esborrar l'avatar"
ERR_EXPORT = "Error en preparar la còpia de les dades de l'usuari"
ERR_AGE = "Error de base de dades en confirmar l'edat"
ERR_LIST_DB = 'Error de base de dades en obtenir els refugis de la llista'
ERR_LIST_WRITE = 'Error de base de dades en modificar la llista de refugis'
ERR_LIST_PRESIGN = 'Error en generar la URL de la imatge'


def _own_profile_response(user, uid, http_status=status.HTTP_200_OK):
    try:
        counts = selectors.get_profile_counts(uid)
    except Exception as exc:
        return server_error(ERR_COUNTS, exc, logger=logger)
    try:
        return Response(own_profile_to_dict(user, counts, r2_media_service.presign), status=http_status)
    except Exception as exc:
        return server_error(ERR_PRESIGN, exc, logger=logger)


def _fetch_own_profile(uid):
    try:
        user = selectors.get_own_profile(uid)
    except Exception as exc:
        return None, server_error(ERR_PROFILE_DB, exc, logger=logger)
    if user is None:
        return None, not_found(f'Usuari amb UID {uid} no trobat')
    return user, None


class UsersCollectionAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        permissions = super().get_permissions()
        return [*permissions, HasProfile()] if self.request.method in ('GET', 'HEAD') else permissions

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=(
            "Obté de cop fins a 50 usuaris, amb la forma pública de `GET /users/{uid}/` (també per al propi UID) i en "
            "l'ordre demanat. Els que no existeixen s'ometen. Cada UID gasta una lectura del límit de peticions. "
            "\nRequereix autenticació."),
        query_serializer=UserLookupSerializer,
        responses={200: openapi.Response(description='Usuaris trobats', schema=PublicUserListSerializer),
                   400: ERROR_400_INVALID_DATA, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN,
                   500: ERROR_500_INTERNAL_ERROR})
    def get(self, request):
        serializer = UserLookupSerializer(data=request.query_params)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            profiles = selectors.list_public_profiles(serializer.validated_data['uids'])
        except Exception as exc:
            return server_error(ERR_LOOKUP_DB, exc, logger=logger)
        try:
            return Response({'results': [public_profile_to_dict(p, r2_media_service.presign) for p in profiles]})
        except Exception as exc:
            return server_error(ERR_PRESIGN, exc, logger=logger)

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=(
            "Crea l'usuari amb l'UID del token de Firebase (i el seu perfil públic, en una transacció). "
            "\nL'idioma per defecte és `en`; es valida contra el catàleg d'idiomes. "
            "\nRequereix autenticació amb token JWT de Firebase."),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'username': openapi.Schema(type=openapi.TYPE_STRING, description="Nom d'usuari"),
                'language': openapi.Schema(type=openapi.TYPE_STRING, description='Idioma (ca, es, en, fr, eu, gl, oc, pt), per defecte en'),
                'birth_date': openapi.Schema(
                    type=openapi.TYPE_STRING, format='date',
                    description="Data de naixement YYYY-MM-DD (opcional). Si es dona i l'usuari té < 16 anys → 403 "
                                "underage. No es desa: només age_confirmed_at i age_threshold."),
            },
            example=EXAMPLE_USER_CREATE_REQUEST),
        responses={
            201: openapi.Response(description='Usuari creat correctament', schema=UserSerializer,
                                  examples={'application/json': EXAMPLE_USER_BASIC}),
            400: ERROR_400_INVALID_DATA, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_UNDERAGE,
            409: ERROR_409_USER_EXISTS, 500: ERROR_500_INTERNAL_ERROR,
        })
    def post(self, request):
        uid = getattr(request, 'user_uid', None)
        if not uid:
            return Response(NOT_AUTHENTICATED, status=status.HTTP_401_UNAUTHORIZED)
        serializer = UserCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        data = serializer.validated_data
        try:
            user = services.create_user(uid=uid, username=data.get('username', ''), language=data.get('language'),
                                        birth_date=data.get('birth_date'))
        except services.UserUnderage:
            return Response(coded_error('underage', UNDERAGE_MESSAGE), status=status.HTTP_403_FORBIDDEN)
        except services.UserAlreadyExists as exc:
            return Response({'error': str(exc)}, status=status.HTTP_409_CONFLICT)
        except services.FirebaseAccountNotFound:
            return Response(coded_error('account_not_found', ACCOUNT_NOT_FOUND_MESSAGE),
                            status=status.HTTP_401_UNAUTHORIZED)
        except Exception as exc:
            return server_error(ERR_CREATE, exc, logger=logger)
        zero = {'num_shared_experiences': 0, 'num_renovated_refuges': 0}
        try:
            return Response(own_profile_to_dict(user, zero, r2_media_service.presign),
                            status=status.HTTP_201_CREATED)
        except Exception as exc:
            return server_error(ERR_PRESIGN, exc, logger=logger)


@method_decorator(transaction.non_atomic_requests, name='dispatch')
class UserDetailAPIView(APIView):
    def dispatch(self, request, *args, **kwargs):
        if request.method == 'DELETE':
            return super().dispatch(request, *args, **kwargs)
        with transaction.atomic():
            return super().dispatch(request, *args, **kwargs)

    def skip_rls_hook(self, request):
        return request.method == 'DELETE'

    def get_permissions(self):
        if self.request.method == 'GET':
            return [IsAuthenticated(), HasProfile()]
        if self.request.method == 'DELETE':
            return [IsAuthenticated(), IsSameUser()]
        return [IsAuthenticated(), HasProfile(), IsSameUser()]

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=(
            "Obté un usuari per UID. El **propi** perfil és complet; el d'un altre usuari (també per a un admin) "
            "només porta `uid`, `username` i `avatar_metadata`. \nRequereix autenticació."),
        responses={
            200: openapi.Response(description='Usuari trobat (perfil propi complet)', schema=UserSerializer,
                                  examples={'application/json': EXAMPLE_USER_WITH_DATA}),
            401: ERROR_401_UNAUTHORIZED, 404: ERROR_404_USER_NOT_FOUND, 500: ERROR_500_INTERNAL_ERROR,
        })
    def get(self, request, uid):
        if uid == request.user_uid:
            user, error = _fetch_own_profile(uid)
            return error or _own_profile_response(user, uid)
        if '\x00' in uid:           # un UID amb NUL no pot existir (i psycopg el rebutja: evita un 500 absurd)
            return not_found(f'Usuari amb UID {uid} no trobat')
        try:
            profile = selectors.get_public_profile(uid)
        except Exception as exc:
            return server_error(ERR_PROFILE_DB, exc, logger=logger)
        if profile is None:
            return not_found(f'Usuari amb UID {uid} no trobat')
        try:
            return Response(public_profile_to_dict(profile, r2_media_service.presign))
        except Exception as exc:
            return server_error(ERR_PRESIGN, exc, logger=logger)

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=("Actualitza el nom d'usuari i/o l'idioma. Almenys un camp. "
                               "\nRequereix autenticació i ser el mateix usuari."),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={'username': openapi.Schema(type=openapi.TYPE_STRING, description="Nom d'usuari"),
                        'language': openapi.Schema(type=openapi.TYPE_STRING, description='Idioma preferit')},
            example=EXAMPLE_USER_UPDATE_REQUEST),
        responses={
            200: openapi.Response(description='Usuari actualitzat', schema=UserSerializer,
                                  examples={'application/json': EXAMPLE_USER_UPDATED}),
            400: ERROR_400_INVALID_DATA, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN,
            404: ERROR_404_USER_NOT_FOUND, 500: ERROR_500_INTERNAL_ERROR,
        })
    def patch(self, request, uid):
        serializer = UserUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            services.update_user(uid, **serializer.validated_data)
        except services.UserNotFound:
            return not_found(f'Usuari amb UID {uid} no trobat')
        except Exception as exc:
            return server_error(ERR_UPDATE, exc, logger=logger)
        user, error = _fetch_own_profile(uid)
        return error or _own_profile_response(user, uid)

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=(
            "Elimina l'usuari: les dades i els fitxers (avatar i fotos) en una sola transacció i, després, el compte "
            "de Firebase Auth. Amb un 500 s'ha de tornar a cridar: les dades poden estar ja esborrades i només faltar "
            "el compte. És idempotent: si l'usuari ja no té dades, també respon 204. El client no ha d'esborrar el "
            "compte de Firebase: només tanca la sessió local. Un compte protegit no es pot eliminar: 403 "
            "`protected_account`. \nRequereix autenticació i ser el mateix usuari."),
        responses={204: SUCCESS_204_NO_CONTENT, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN,
                   500: ERROR_500_INTERNAL_ERROR})
    def delete(self, request, uid):
        try:
            services.delete_user(uid)
        except services.ProtectedAccount:
            return Response(coded_error('protected_account', PROTECTED_ACCOUNT_MESSAGE),
                            status=status.HTTP_403_FORBIDDEN)
        except Exception as exc:
            return server_error(ERR_DELETE_USER, exc, logger=logger)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserAvatarAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsSameUser]

    @swagger_auto_schema(
        tags=['Users'],
        operation_description="Elimina l'avatar (fila i fitxers d'R2). \nRequereix autenticació i ser el mateix usuari.",
        manual_parameters=[openapi.Parameter('uid', openapi.IN_PATH, description="UID de l'usuari",
                                             type=openapi.TYPE_STRING, required=True)],
        responses={204: SUCCESS_204_NO_CONTENT, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN,
                   404: ERROR_404_AVATAR_NOT_FOUND, 500: ERROR_500_INTERNAL_ERROR})
    def delete(self, request, uid):
        try:
            services.delete_avatar(uid)
        except services.AvatarNotFound as exc:
            return not_found(str(exc))
        except services.AvatarStorageError as exc:
            return server_error(ERR_AVATAR_R2, exc, logger=logger)
        except Exception as exc:
            return server_error(ERR_AVATAR_DB, exc, logger=logger)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserAgeConfirmationAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsSameUser]

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=(
            "Confirma l'edat a partir de la data de naixement (YYYY-MM-DD). Amb < 16 anys retorna 403 "
            "{error: 'underage'}. La data NO es desa (minimització): només age_confirmed_at i age_threshold=16."),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT, required=['birth_date'],
            properties={'birth_date': openapi.Schema(type=openapi.TYPE_STRING, format='date')},
            example=EXAMPLE_AGE_CONFIRMATION_REQUEST),
        responses={
            200: openapi.Response(description='Edat confirmada', schema=UserSerializer,
                                  examples={'application/json': EXAMPLE_USER_WITH_DATA}),
            400: ERROR_400_INVALID_DATA, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_UNDERAGE,
            404: ERROR_404_USER_NOT_FOUND, 500: ERROR_500_INTERNAL_ERROR,
        })
    def patch(self, request, uid):
        serializer = AgeConfirmationSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            services.confirm_age(uid, serializer.validated_data['birth_date'])
        except services.UserUnderage:
            return Response(coded_error('underage', UNDERAGE_MESSAGE), status=status.HTTP_403_FORBIDDEN)
        except services.UserNotFound:
            return not_found(f'Usuari amb UID {uid} no trobat')
        except Exception as exc:
            return server_error(ERR_AGE, exc, logger=logger)
        user, error = _fetch_own_profile(uid)
        return error or _own_profile_response(user, uid)


class UserDataExportAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsSameUser]

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=(
            "Còpia de totes les dades de l'usuari en JSON (drets d'accés i portabilitat, art. 15 i 20 RGPD). Les fotos "
            "i els vídeos hi són amb un enllaç que caduca al cap d'una hora. També per a un usuari bloquejat. "
            "\nRequereix autenticació i ser el mateix usuari."),
        responses={200: openapi.Response(description="Dades de l'usuari", schema=openapi.Schema(type=openapi.TYPE_OBJECT)),
                   401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN, 500: ERROR_500_INTERNAL_ERROR})
    def get(self, request, uid):
        try:
            data = data_export.export_user_data(uid, r2_media_service.presign)
        except Exception as exc:
            return server_error(ERR_EXPORT, exc, logger=logger)
        response = Response(data)
        response['Cache-Control'] = 'no-store'
        return response


class _RefugeListAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsSameUser]
    kind = None
    add = None
    body_serializer = RefugeIdSerializer

    def _extra(self, row):
        return {}

    def _list(self, request, uid):
        try:
            rows = selectors.list_refuges(self.kind, uid)
        except Exception as exc:
            return server_error(ERR_LIST_DB, exc, logger=logger)
        try:
            results = [{**refuge_summary_to_dict(row.refuge, media, r2_media_service.presign), **self._extra(row)}
                       for row, media in rows]
        except Exception as exc:
            return server_error(ERR_LIST_PRESIGN, exc, logger=logger)
        return Response({'count': len(results), 'results': results})

    def _add(self, request, uid):
        serializer = self.body_serializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            row = getattr(services, self.add)(uid, **serializer.validated_data)
            found = selectors.get_refuge_with_first_media(serializer.validated_data['refuge_id'])
        except services.RefugeNotFound as exc:
            return not_found(str(exc))
        except Exception as exc:
            return server_error(ERR_LIST_WRITE, exc, logger=logger)
        try:
            return Response({**refuge_summary_to_dict(found[0], found[1], r2_media_service.presign),
                             **self._extra(row)})
        except Exception as exc:
            return server_error(ERR_LIST_PRESIGN, exc, logger=logger)


class UserFavouriteRefugesAPIView(_RefugeListAPIView):
    kind, add = 'favourite', 'add_favourite'

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=("Refugis preferits de l'usuari (en ordre d'afegit), amb la primera foto visible. "
                               "\nRequereix autenticació i ser el mateix usuari."),
        responses={200: openapi.Response(description='Preferits', schema=UserRefugeListSerializer),
                   401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN, 500: ERROR_500_INTERNAL_ERROR})
    def get(self, request, uid):
        return self._list(request, uid)

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=("Afegeix un refugi als preferits (idempotent: `ON CONFLICT DO NOTHING`) i en retorna "
                               "el resum. \nRequereix autenticació i ser el mateix usuari."),
        request_body=RefugeIdSerializer,
        responses={200: openapi.Response(description='Refugi afegit', schema=UserRefugeInfoSerializer),
                   400: ERROR_400_INVALID_DATA, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN,
                   404: ERROR_404_USER_OR_REFUGI, 500: ERROR_500_INTERNAL_ERROR})
    def post(self, request, uid):
        return self._add(request, uid)


class UserVisitedRefugesAPIView(_RefugeListAPIView):
    kind, add = 'visited', 'add_visited'
    body_serializer = VisitedRefugeSerializer

    def _extra(self, row):
        return {'visited_on': isoformat_madrid(row.visited_on)}

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=("Refugis visitats de l'usuari (en ordre d'afegit), amb la primera foto visible i "
                               "el dia de l'última visita coneguda (`visited_on`). "
                               "\nRequereix autenticació i ser el mateix usuari."),
        responses={200: openapi.Response(description='Visitats', schema=VisitedRefugeListSerializer),
                   401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN, 500: ERROR_500_INTERNAL_ERROR})
    def get(self, request, uid):
        return self._list(request, uid)

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=("Afegeix un refugi als visitats (idempotent) i en retorna el resum. Si ja hi era, es "
                               "queda la data de visita més recent. "
                               "\nRequereix autenticació i ser el mateix usuari."),
        request_body=VisitedRefugeSerializer,
        responses={200: openapi.Response(description='Refugi afegit', schema=VisitedRefugeInfoSerializer),
                   400: ERROR_400_INVALID_DATA, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN,
                   404: ERROR_404_USER_OR_REFUGI, 500: ERROR_500_INTERNAL_ERROR})
    def post(self, request, uid):
        return self._add(request, uid)


class _RefugeListDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsSameUser]
    remove = None

    def delete(self, request, uid, refuge_id):
        try:
            getattr(services, self.remove)(uid, refuge_id)
        except services.RefugeNotFound as exc:
            return not_found(str(exc))
        except Exception as exc:
            return server_error(ERR_LIST_WRITE, exc, logger=logger)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserFavouriteRefugesDetailAPIView(_RefugeListDetailAPIView):
    remove = 'remove_favourite'

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=("Treu un refugi dels preferits (204 també si no hi era). "
                               "\nRequereix autenticació i ser el mateix usuari."),
        responses={204: SUCCESS_204_NO_CONTENT, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN,
                   404: ERROR_404_USER_OR_REFUGI, 500: ERROR_500_INTERNAL_ERROR})
    def delete(self, request, uid, refuge_id):
        return super().delete(request, uid, refuge_id)


class UserVisitedRefugesDetailAPIView(_RefugeListDetailAPIView):
    remove = 'remove_visited'

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=("Treu un refugi dels visitats (204 també si no hi era). "
                               "\nRequereix autenticació i ser el mateix usuari."),
        responses={204: SUCCESS_204_NO_CONTENT, 401: ERROR_401_UNAUTHORIZED, 403: ERROR_403_FORBIDDEN,
                   404: ERROR_404_USER_OR_REFUGI, 500: ERROR_500_INTERNAL_ERROR})
    def delete(self, request, uid, refuge_id):
        return super().delete(request, uid, refuge_id)
