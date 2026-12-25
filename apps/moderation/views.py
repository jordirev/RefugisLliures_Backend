"""
Vistes de `moderation`: denunciar un mitjà o un text, llistar i resoldre denúncies (admins) i avisos de l'usuari.

POST  /api/media/reports/                        IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed
POST  /api/text-reports/                         IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed
GET   /api/admin/{media,text}-reports/           IsAuthenticated + HasProfile + IsNotBlocked + IsFirebaseAdmin
PATCH /api/admin/{media,text}-reports/{id}/      IsAuthenticated + HasProfile + IsNotBlocked + IsFirebaseAdmin
GET   /api/users/{uid}/moderation-notices/       IsAuthenticated + HasProfile + IsSameUser (només el mateix usuari, D41)

Les vistes només validen l'entrada, criden `selectors.x(...)` / `services.x(...)` com a atributs de mòdul i serialitzen
(el context de RLS el fixa el hook de `apps/core/rls_hook.py`). Ordre: permisos -> validació (400) -> existència (404) -> estat
(403/409). Els 500 porten `{error, error_id}` (`server_error`), mai el text de l'excepció.
"""
import json
import logging

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth.permissions import HasProfile, IsAgeConfirmed, IsFirebaseAdmin, IsNotBlocked, IsSameUser, coded_error
from apps.uploads.media import r2_media_service
from apps.core.swagger.error_responses import (
    ERROR_400_INVALID_DATA, ERROR_401_UNAUTHORIZED, ERROR_403_ADMIN_ONLY, ERROR_403_FORBIDDEN,
    ERROR_403_REPORT_FORBIDDEN, ERROR_403_TEXT_REPORT_FORBIDDEN, ERROR_404_MEDIA_NOT_FOUND,
    ERROR_404_REPORT_NOT_FOUND, ERROR_404_TEXT_NOT_FOUND, ERROR_409_ALREADY_REPORTED, ERROR_409_ALREADY_RESOLVED,
    ERROR_409_TEXT_RESOLVE, ERROR_422_IDEMPOTENCY_KEY_REUSED, ERROR_500_INTERNAL_ERROR)
from apps.core.swagger.examples import (
    EXAMPLE_ADMIN_MEDIA_REPORT_RESOLVE_REQUEST, EXAMPLE_ADMIN_MEDIA_REPORT_RESOLVE_RESPONSE,
    EXAMPLE_ADMIN_MEDIA_REPORTS_LIST, EXAMPLE_ADMIN_TEXT_REPORT_RESOLVE_RESPONSE, EXAMPLE_ADMIN_TEXT_REPORTS_LIST,
    EXAMPLE_MEDIA_REPORT_REQUEST, EXAMPLE_MEDIA_REPORT_RESPONSE, EXAMPLE_MODERATION_NOTICES,
    EXAMPLE_TEXT_REPORT_REQUEST, EXAMPLE_TEXT_REPORT_RESPONSE)
from apps.audit import services as audit
from apps.core.errors import invalid_data, server_error
from apps.idempotency.decorators import IDEMPOTENCY_KEY_PARAM, idempotent

from . import selectors, services
from .serializers import (
    MediaReportCreateSerializer, MediaReportListQuerySerializer, MediaReportResolveSerializer,
    MediaReportResponseSerializer, TextReportCreateSerializer, TextReportResponseSerializer, notice_to_dict,
    report_row_to_dict, text_report_row_to_dict)

logger = logging.getLogger(__name__)

ERR_CREATE = 'Error de base de dades en crear la denúncia'
ERR_LIST = 'Error en obtenir les denúncies'
ERR_RESOLVE = 'Error de base de dades en resoldre la denúncia'
ERR_HOLD = "Error en conservar l'evidència a R2"
ALREADY_REPORTED_MESSAGE = 'Ja has denunciat aquest contingut'
OWN_MESSAGE = 'No pots denunciar un contingut que has publicat tu'
MEDIA_REVIEW_MESSAGE = "Abans cal resoldre la denúncia d'abús de menors d'una foto d'aquesta experiència"
ERR_NOTICES = 'Error de base de dades en obtenir els avisos de moderació'


def _uid(request):
    return getattr(request, 'user_uid', None) or getattr(getattr(request, 'user', None), 'uid', None)


# ========== /api/media/reports/ ==========

class MediaReportsAPIView(APIView):
    """Denúncia d'un mitjà per part d'un usuari"""
    permission_classes = [IsAuthenticated, HasProfile, IsNotBlocked, IsAgeConfirmed]

    @swagger_auto_schema(
        tags=['Media Moderation'],
        operation_description=(
            "Denuncia un mitjà (de refugi o d'experiència). `details` és obligatori si `reason` = other (≤ 1000 "
            "caràcters). L'`id` és un UUID opac.\n\n"
            "Autoocultació immediata (prioritat alta): child_sexual_abuse, child_endangerment, "
            "sexual_nonconsensual, terrorism_extremism, my_image. La resta s'oculta a partir de 3 "
            "denunciants diferents.\n\n"
            "403 own_media si l'autor denuncia el seu propi mitjà · 409 already_reported si ja l'havia denunciat · "
            "404 si el mitjà és retirat o evidència retinguda.\n\n"
            f"Exemple de petició: `{json.dumps(EXAMPLE_MEDIA_REPORT_REQUEST, ensure_ascii=False)}`"
        ),
        manual_parameters=[IDEMPOTENCY_KEY_PARAM],
        request_body=MediaReportCreateSerializer,
        responses={
            201: openapi.Response('Denúncia creada', MediaReportResponseSerializer,
                                  examples={'application/json': EXAMPLE_MEDIA_REPORT_RESPONSE}),
            400: ERROR_400_INVALID_DATA,
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_REPORT_FORBIDDEN,
            404: ERROR_404_MEDIA_NOT_FOUND,
            409: ERROR_409_ALREADY_REPORTED,
            422: ERROR_422_IDEMPOTENCY_KEY_REUSED,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    @idempotent
    def post(self, request):
        serializer = MediaReportCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        data = serializer.validated_data
        try:
            result = services.create_report(
                reporter_uid=_uid(request), refuge_id=data['refuge_id'], media_key=data['media_key'],
                reason=data['reason'], details=data.get('details'))
        except services.RefugeNotFound:
            return Response({'error': 'Refugi not found'}, status=status.HTTP_404_NOT_FOUND)
        except services.MediaNotFound:
            return Response({'error': 'Media not found'}, status=status.HTTP_404_NOT_FOUND)
        except services.OwnMedia:
            return Response(coded_error('own_media', OWN_MESSAGE),
                            status=status.HTTP_403_FORBIDDEN)
        except services.AlreadyReported:
            return Response(coded_error('already_reported', ALREADY_REPORTED_MESSAGE),
                            status=status.HTTP_409_CONFLICT)
        except Exception as exc:
            return server_error(ERR_CREATE, exc, logger=logger)
        return Response(result, status=status.HTTP_201_CREATED)


# ========== /api/text-reports/ ==========

class TextReportsAPIView(APIView):
    """Denúncia del text d'una experiència, un dubte o una resposta"""
    permission_classes = [IsAuthenticated, HasProfile, IsNotBlocked, IsAgeConfirmed]

    @swagger_auto_schema(
        tags=['Media Moderation'],
        operation_description=(
            "Denuncia el text d'una experiència, un dubte o una resposta (`content_type` + `content_id`), amb els "
            "mateixos motius que un mitjà. `details` és obligatori si `reason` = other (≤ 1000 caràcters). La denúncia "
            "no oculta el text: el revisa un moderador.\n\n"
            "403 own_content si és un text teu · 409 already_reported si ja l'havies denunciat i no ha canviat · 404 "
            "not_found si no existeix.\n\n"
            f"Exemple de petició: `{json.dumps(EXAMPLE_TEXT_REPORT_REQUEST, ensure_ascii=False)}`"
        ),
        manual_parameters=[IDEMPOTENCY_KEY_PARAM],
        request_body=TextReportCreateSerializer,
        responses={
            201: openapi.Response('Denúncia creada', TextReportResponseSerializer,
                                  examples={'application/json': EXAMPLE_TEXT_REPORT_RESPONSE}),
            400: ERROR_400_INVALID_DATA,
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_TEXT_REPORT_FORBIDDEN,
            404: ERROR_404_TEXT_NOT_FOUND,
            409: ERROR_409_ALREADY_REPORTED,
            422: ERROR_422_IDEMPOTENCY_KEY_REUSED,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    @idempotent
    def post(self, request):
        serializer = TextReportCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            result = services.create_text_report(reporter_uid=_uid(request), **serializer.validated_data)
        except services.TextNotFound:
            return Response(coded_error('not_found', 'El contingut no existeix'), status=status.HTTP_404_NOT_FOUND)
        except services.OwnText:
            return Response(coded_error('own_content', OWN_MESSAGE), status=status.HTTP_403_FORBIDDEN)
        except services.AlreadyReported:
            return Response(coded_error('already_reported', ALREADY_REPORTED_MESSAGE), status=status.HTTP_409_CONFLICT)
        except Exception as exc:
            return server_error(ERR_CREATE, exc, logger=logger)
        return Response(result, status=status.HTTP_201_CREATED)


# ========== /api/admin/media-reports/ i /api/admin/text-reports/ ==========

class _AdminReportsAPIView(APIView):
    """GET de les denúncies d'una cua, amb el filtre `status`; la consulta queda a l'auditoria."""
    permission_classes = [IsAuthenticated, HasProfile, IsNotBlocked, IsFirebaseAdmin]
    audit_target = None

    def _reports(self, report_status):
        raise NotImplementedError

    def _list(self, request):
        query = MediaReportListQuerySerializer(data=request.query_params)
        if not query.is_valid():
            return invalid_data(query.errors)
        report_status = query.validated_data['status']
        try:
            reports = self._reports(report_status)
            audit.audit_log_service.log(_uid(request), audit.ACTION_REPORTS_LIST, self.audit_target, report_status,
                                        {'count': len(reports)})
        except Exception as exc:
            return server_error(ERR_LIST, exc, logger=logger)
        return Response({'count': len(reports), 'reports': reports}, status=status.HTTP_200_OK)


class AdminMediaReportsAPIView(_AdminReportsAPIView):
    """Denúncies de mitjans per a moderadors"""
    audit_target = 'media_reports'

    def _reports(self, report_status):
        return [report_row_to_dict(row, r2_media_service.presign) for row in selectors.list_reports(report_status)]

    @swagger_auto_schema(
        tags=['Media Moderation'],
        operation_description=(
            "Llista les denúncies (prioritat alta primer, després per data). Cada denúncia porta `media` (MediaItem + "
            "status) si el mitjà encara existeix; l'evidència retinguda a moderation-hold/ no es previsualitza. "
            "`reporter_uid` és `system` en les automàtiques i `unknown` en les anonimitzades.\n\n"
            "Requereix ser administrador."
        ),
        manual_parameters=[
            openapi.Parameter('status', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                              enum=['pending', 'resolved'], default='pending', required=False),
        ],
        responses={
            200: openapi.Response('Llista de denúncies',
                                  examples={'application/json': EXAMPLE_ADMIN_MEDIA_REPORTS_LIST}),
            400: ERROR_400_INVALID_DATA,
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_ADMIN_ONLY,
            500: ERROR_500_INTERNAL_ERROR,
        }
    )
    def get(self, request):
        return self._list(request)


class AdminTextReportsAPIView(_AdminReportsAPIView):
    """Denúncies de textos per a moderadors"""
    audit_target = 'text_reports'

    def _reports(self, report_status):
        return [text_report_row_to_dict(row) for row in selectors.list_text_reports(report_status)]

    @swagger_auto_schema(
        tags=['Media Moderation'],
        operation_description=(
            "Llista les denúncies de textos (prioritat alta primer, després per data). `text` és el que es va "
            "denunciar; `current_text`, el d'ara (`null` si ja no existeix), i `removed_text`, el que es va retirar. "
            "`reporter_uid` és `unknown` si el denunciant ha esborrat el compte.\n\n"
            "Requereix ser administrador."
        ),
        manual_parameters=[
            openapi.Parameter('status', openapi.IN_QUERY, type=openapi.TYPE_STRING,
                              enum=['pending', 'resolved'], default='pending', required=False),
        ],
        responses={
            200: openapi.Response('Llista de denúncies',
                                  examples={'application/json': EXAMPLE_ADMIN_TEXT_REPORTS_LIST}),
            400: ERROR_400_INVALID_DATA,
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_ADMIN_ONLY,
            500: ERROR_500_INTERNAL_ERROR,
        }
    )
    def get(self, request):
        return self._list(request)


class _AdminReportDetailAPIView(APIView):
    """PATCH que resol una denúncia amb `services.<resolver>`."""
    permission_classes = [IsAuthenticated, HasProfile, IsNotBlocked, IsFirebaseAdmin]
    resolver = None

    def _resolve(self, request, report_id):
        serializer = MediaReportResolveSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            result = getattr(services, self.resolver)(
                report_id=report_id, action=serializer.validated_data['action'],
                statement=serializer.validated_data['statement'], admin_uid=_uid(request))
        except services.ReportNotFound:
            return Response({'error': 'Report not found'}, status=status.HTTP_404_NOT_FOUND)
        except services.AlreadyResolved:
            return Response(coded_error('already_resolved', 'La denúncia ja està resolta'),
                            status=status.HTTP_409_CONFLICT)
        except services.MediaReviewPending:
            return Response(coded_error('media_review_pending', MEDIA_REVIEW_MESSAGE), status=status.HTTP_409_CONFLICT)
        except services.EvidenceHoldError as exc:
            return server_error(ERR_HOLD, exc, logger=logger)
        except Exception as exc:
            return server_error(ERR_RESOLVE, exc, logger=logger)
        return Response(result, status=status.HTTP_200_OK)


class AdminMediaReportDetailAPIView(_AdminReportDetailAPIView):
    """Resolució de la denúncia d'un mitjà per un moderador"""
    resolver = 'resolve_report'

    @swagger_auto_schema(
        tags=['Media Moderation'],
        operation_description=(
            "Resol la denúncia (i totes les pendents del mateix mitjà, amb una sola decisió).\n"
            "- dismiss: el mitjà torna a ser visible\n"
            "- remove: status = removed\n"
            "- remove_and_strike: removed + 1 strike; amb 3 strikes o CSAM confirmat → user.is_blocked = true\n"
            "- CSAM confirmat: el fitxer es mou a moderation-hold/ (si R2 falla, 500 i res no canvia)\n\n"
            "`statement` és la declaració de motius que rep l'usuari afectat (art. 17 DSA).\n\n"
            "Requereix ser administrador.\n\n"
            f"Exemple de petició: `{json.dumps(EXAMPLE_ADMIN_MEDIA_REPORT_RESOLVE_REQUEST, ensure_ascii=False)}`"
        ),
        request_body=MediaReportResolveSerializer,
        responses={
            200: openapi.Response('Denúncia resolta',
                                  examples={'application/json': EXAMPLE_ADMIN_MEDIA_REPORT_RESOLVE_RESPONSE}),
            400: ERROR_400_INVALID_DATA,
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_ADMIN_ONLY,
            404: ERROR_404_REPORT_NOT_FOUND,
            409: ERROR_409_ALREADY_RESOLVED,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    def patch(self, request, id):
        return self._resolve(request, id)


class AdminTextReportDetailAPIView(_AdminReportDetailAPIView):
    """Resolució de la denúncia d'un text per un moderador"""
    resolver = 'resolve_text_report'

    @swagger_auto_schema(
        tags=['Media Moderation'],
        operation_description=(
            "Resol la denúncia (i totes les pendents del mateix text, amb una sola decisió).\n"
            "- dismiss: el text es queda com està i l'autor no rep cap avís\n"
            "- remove: el text s'esborra; amb un dubte o una resposta, també les respostes que en pengen, i amb una "
            "experiència, les fotos\n"
            "- remove_and_strike: el mateix + 1 strike; amb 3 strikes o child_sexual_abuse → user.is_blocked = true\n\n"
            "`statement` és la declaració de motius que rep l'autor (art. 17 DSA).\n\n"
            "409 media_review_pending: una foto de l'experiència té una denúncia child_sexual_abuse pendent, que s'ha "
            "de resoldre abans.\n\n"
            "Requereix ser administrador.\n\n"
            f"Exemple de petició: `{json.dumps(EXAMPLE_ADMIN_MEDIA_REPORT_RESOLVE_REQUEST, ensure_ascii=False)}`"
        ),
        request_body=MediaReportResolveSerializer,
        responses={
            200: openapi.Response('Denúncia resolta',
                                  examples={'application/json': EXAMPLE_ADMIN_TEXT_REPORT_RESOLVE_RESPONSE}),
            400: ERROR_400_INVALID_DATA,
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_ADMIN_ONLY,
            404: ERROR_404_REPORT_NOT_FOUND,
            409: ERROR_409_TEXT_RESOLVE,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    def patch(self, request, id):
        return self._resolve(request, id)


# ========== /api/users/{uid}/moderation-notices/ ==========

class UserModerationNoticesAPIView(APIView):
    """GET: avisos de moderació de l'usuari (declaració de motius, art. 17 DSA)"""
    permission_classes = [IsAuthenticated, HasProfile, IsSameUser]

    @swagger_auto_schema(
        tags=['Users'],
        operation_description=(
            "Llista els avisos de moderació de l'usuari (més recents primer): ocultacions cautelars, "
            "retirades, strikes, bloquejos i restauracions, amb la motivació i la via de recurs. Només el mateix usuari."
        ),
        responses={
            200: openapi.Response(description='Avisos de moderació',
                                  examples={'application/json': EXAMPLE_MODERATION_NOTICES}),
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_FORBIDDEN,
            500: ERROR_500_INTERNAL_ERROR,
        }
    )
    def get(self, request, uid):
        try:
            notices = [notice_to_dict(n) for n in selectors.list_notices(uid)]
        except Exception as exc:
            return server_error(ERR_NOTICES, exc, logger=logger)
        return Response({'notices': notices}, status=status.HTTP_200_OK)
