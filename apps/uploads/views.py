import json
import logging

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth.permissions import HasProfile, IsAgeConfirmed, IsNotBlocked, coded_error, is_firebase_admin
from apps.core.swagger.error_responses import (
    ERROR_400_INVALID_DATA,
    ERROR_401_UNAUTHORIZED,
    ERROR_403_UPLOAD_FORBIDDEN,
    ERROR_404_REFUGI_NOT_FOUND,
    ERROR_500_INTERNAL_ERROR,
)
from apps.core.swagger.examples import (
    EXAMPLE_UPLOAD_CONFIRM_REQUEST,
    EXAMPLE_UPLOAD_CONFIRM_RESPONSE,
    EXAMPLE_UPLOAD_INTENT_REQUEST,
    EXAMPLE_UPLOAD_INTENT_RESPONSE,
)
from apps.core import rate_limit
from apps.core.errors import invalid_data, not_found, server_error

from . import services
from .serializers import (
    UploadConfirmResponseSerializer,
    UploadConfirmSerializer,
    UploadIntentCreateSerializer,
    UploadIntentResponseSerializer,
)

logger = logging.getLogger(__name__)

ERR_CREATE = 'Error en crear els intents de pujada'
ERR_CONFIRM = 'Error en confirmar les pujades'

NOT_OWNER_MESSAGE = "No ets el creador d'aquesta experiència"
NOT_PARTICIPANT_MESSAGE = "Només qui ha organitzat la reforma o s'hi ha apuntat hi pot afegir fotos"
NOT_FINISHED_MESSAGE = 'Les fotos s\'hi poden afegir quan la reforma ha acabat'
SOURCE_ADMIN_MESSAGE = "Només un administrador pot indicar d'on ve una foto"
TOO_MANY_PENDING_MESSAGE = (
    'Tens massa pujades pendents. Espera que acabin (o que caduquin) abans de començar-ne de noves')


class UploadIntentsAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsNotBlocked, IsAgeConfirmed]

    @swagger_auto_schema(
        tags=['Media Upload'],
        operation_description=(
            "Crea fins a 10 intents de pujada. Per a cada fitxer es retorna una URL PUT prefirmada "
            "(600 s) a `quarantine/{upload_id}` amb Content-Type i Content-Length signats. "
            "Després de pujar els bytes cal cridar `/api/media/upload-intents/confirm/`.\n\n"
            "Límits: imatge ≤ 15 MB (jpeg/png/webp/heic/heif), vídeo ≤ 50 MB (mp4/quicktime/webm); "
            "l'avatar només accepta una imatge.\n\n"
            "Requereix autenticació, edat confirmada i compte no bloquejat.\n\n"
            "`target=renovation` amb `renovation_id`: fotos de com ha quedat el refugi. Només per a qui l'ha organitzada "
            "o hi participa, i quan ja ha acabat. Surten també a les fotos del refugi.\n\n"
            "`external_source_url` (opcional, només admins i `target=refuge`): pàgina d'on venen les fotos.\n\n"
            "`files[].taken_at` (opcional, ISO 8601; sense desplaçament, hora de Madrid): quan es va fer la foto. "
            "Només es fa servir si el fitxer no porta la data a l'EXIF; una data impossible o futura s'ignora.\n\n"
            f"Quota: com a molt {services.MAX_PENDING_INTENTS} intents pendents (sense confirmar ni caducar) per "
            "usuari; si se supera, 429 `too_many_pending_uploads`.\n\n"
            f"Exemple de petició: `{json.dumps(EXAMPLE_UPLOAD_INTENT_REQUEST)}`"
        ),
        request_body=UploadIntentCreateSerializer,
        responses={
            201: openapi.Response('Intents creats', UploadIntentResponseSerializer,
                                  examples={'application/json': EXAMPLE_UPLOAD_INTENT_RESPONSE}),
            400: ERROR_400_INVALID_DATA,
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_UPLOAD_FORBIDDEN,
            404: ERROR_404_REFUGI_NOT_FOUND,
            409: 'La reforma encara no ha acabat (`renovation_not_finished`, només `target=renovation`)',
            429: 'Massa intents de pujada pendents (`too_many_pending_uploads`) o massa fotos (`rate_limited`)',
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    def post(self, request):
        serializer = UploadIntentCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        data = serializer.validated_data
        rejected = rate_limit.charge_photos(request, [f['content_type'] for f in data['files']])
        if rejected:
            return rejected
        try:
            result = services.create_upload_intents(
                uid=getattr(request, 'user_uid', None),
                target=data['target'],
                files=[{'content_type': f['content_type'], 'size': f['size'], 'taken_at': f.get('taken_at')}
                       for f in data['files']],
                refuge_id=data.get('refuge_id'),
                experience_id=data.get('experience_id'),
                renovation_id=data.get('renovation_id'),
                is_admin=is_firebase_admin(request),
                external_source_url=data.get('external_source_url'),
            )
        except (services.RefugeNotFound, services.ExperienceNotFound, services.RenovationNotFound) as exc:
            return not_found(str(exc))
        except services.NotOwner:
            return Response(coded_error('not_owner', NOT_OWNER_MESSAGE), status=status.HTTP_403_FORBIDDEN)
        except services.NotParticipant:
            return Response(coded_error('not_participant', NOT_PARTICIPANT_MESSAGE), status=status.HTTP_403_FORBIDDEN)
        except services.RenovationNotFinished:
            return Response(coded_error('renovation_not_finished', NOT_FINISHED_MESSAGE),
                            status=status.HTTP_409_CONFLICT)
        except services.SourceNotAllowed:
            return Response(coded_error('admin_required', SOURCE_ADMIN_MESSAGE), status=status.HTTP_403_FORBIDDEN)
        except services.InvalidRefuge as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except services.TooManyPendingUploads:
            return Response(coded_error('too_many_pending_uploads', TOO_MANY_PENDING_MESSAGE),
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        except Exception as exc:
            return server_error(ERR_CREATE, exc, logger=logger)
        return Response(result, status=status.HTTP_201_CREATED)


class UploadIntentsConfirmAPIView(APIView):
    permission_classes = [IsAuthenticated, HasProfile, IsNotBlocked, IsAgeConfirmed]

    @swagger_auto_schema(
        tags=['Media Upload'],
        operation_description=(
            "Processa els fitxers pujats: comprova mida i tipus real (magic bytes + obertura), "
            "recodifica (WebP 2048 px + miniatura 400 px; vídeo sense metadades + pòster), elimina "
            "EXIF/GPS, passa la moderació per hash i publica amb clau UUID.\n\n"
            "`failed[].reason` ∈ missing_object | too_large | invalid_type | processing_error | moderation_blocked | "
            "retry_later. Idempotent: confirmar dues vegades el mateix upload_id retorna el mateix MediaItem.\n\n"
            "`retry_later`: el fitxer no ha tingut temps de processar-se en aquesta petició i segueix pendent; cal "
            "tornar a confirmar aquests upload_id (sense repetir el PUT), amb un màxim de reintents.\n\n"
            f"Exemple de petició: `{json.dumps(EXAMPLE_UPLOAD_CONFIRM_REQUEST)}`"
        ),
        request_body=UploadConfirmSerializer,
        responses={
            200: openapi.Response('Resultat del processament', UploadConfirmResponseSerializer,
                                  examples={'application/json': EXAMPLE_UPLOAD_CONFIRM_RESPONSE}),
            400: ERROR_400_INVALID_DATA,
            401: ERROR_401_UNAUTHORIZED,
            403: ERROR_403_UPLOAD_FORBIDDEN,
            500: ERROR_500_INTERNAL_ERROR,
        },
    )
    def post(self, request):
        serializer = UploadConfirmSerializer(data=request.data)
        if not serializer.is_valid():
            return invalid_data(serializer.errors)
        try:
            result = services.confirm_upload_intents(uid=getattr(request, 'user_uid', None),
                                                     upload_ids=serializer.validated_data['upload_ids'])
        except Exception as exc:
            return server_error(ERR_CONFIRM, exc, logger=logger)
        return Response(result, status=status.HTTP_200_OK)
