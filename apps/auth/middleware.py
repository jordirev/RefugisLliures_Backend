"""
Middleware per verificar tokens JWT de Firebase Auth
"""
import logging
from django.utils.deprecation import MiddlewareMixin
from firebase_admin import auth
from rest_framework import status
from django.http import JsonResponse

from apps.auth.authentication import FirebaseUser
from apps.core.rls_hook import is_admin_claims

logger = logging.getLogger(__name__)


class FirebaseAuthenticationMiddleware(MiddlewareMixin):
    """
    Middleware per validar tokens JWT de Firebase Auth.
    Verifica el token del header Authorization i afegeix la informació de l'usuari a request.user
    """
    
    # Endpoints que no requereixen autenticació
    EXCLUDED_PATHS = [
        '/api/health/',
        '/api/refuges/',
        '/swagger/',
        '/swagger.json',
        '/swagger.yaml',
        '/redoc/',
    ]
    
    def process_request(self, request):
        """
        Processa la request abans que arribi a la vista.
        Verifica el token JWT si està present.
        Si el path està exclòs i no hi ha token, permet continuar.
        Si hi ha token (exclòs o no), el valida i configura request.user.
        """
        # Obté el token del header Authorization
        auth_header = request.META.get('HTTP_AUTHORIZATION', '')
        
        # Comprova si el path està exclòs
        is_path_excluded = self._is_path_excluded(request.path)
        
        # Si no hi ha token i el path està exclòs, permet continuar sense autenticació
        if not auth_header and is_path_excluded:
            return None
        
        # Si no hi ha token i el path NO està exclòs, retorna error
        if not auth_header:
            return self._unauthorized_response('Token d\'autenticació no proporcionat')
        
        # Extreu el token del format "Bearer <token>"
        token_parts = auth_header.split()
        if len(token_parts) != 2 or token_parts[0].lower() != 'bearer':
            # Si el token és mal format i el path està exclòs, permet continuar
            if is_path_excluded:
                return None
            return self._unauthorized_response('Format de token invàlid')
        
        token = token_parts[1]
        
        try:
            # Verifica el token amb Firebase Admin SDK
            decoded_token = auth.verify_id_token(token)
            if is_admin_claims(decoded_token):
                # Un admin retirat o deshabilitat perd l'accés ara, no quan caduca el token (~1 h). És una crida a
                # Firebase: només es fa per als admins. Si falla, cap `except` deixa passar la petició.
                decoded_token = auth.verify_id_token(token, check_revoked=True)
            
            # Afegeix la informació de l'usuari a la request
            request.firebase_user = decoded_token
            request.user_uid = decoded_token.get('uid')
            # Extreu els custom claims del token
            request.user_claims = decoded_token
            
            request.user = FirebaseUser(decoded_token.get('uid'), decoded_token)
            
            logger.debug("Token verificat correctament")  # sense l'UID: no es registren identificadors personals
            return None
            
        except auth.ExpiredIdTokenError:
            logger.warning("Token JWT expirat")
            return self._unauthorized_response('Token expirat')
            
        except auth.RevokedIdTokenError:
            logger.warning("Token JWT revocat")
            return self._unauthorized_response('Token revocat')
            
        except auth.UserDisabledError:
            logger.warning("Token JWT d'un compte deshabilitat")
            return self._unauthorized_response('Token revocat')
            
        except auth.InvalidIdTokenError as e:
            # Mai el text de l'error: porta camps d'un token sense verificar, que pot escriure qualsevol
            logger.warning(f"Token JWT invàlid ({type(e).__name__})")
            return self._unauthorized_response('Token invàlid')
            
        except Exception as e:
            # El detall de l'error (configuració, certificats, xarxa) no es retorna al client.
            logger.error(f"Error verificant token ({type(e).__name__})")
            return self._unauthorized_response('Error verificant el token')
    
    def _is_path_excluded(self, path):
        """Comprova si el path està exclòs de l'autenticació"""
        for excluded_path in self.EXCLUDED_PATHS:
            if path.startswith(excluded_path):
                return True
        return False
    
    def _unauthorized_response(self, message):
        """Retorna una resposta 401 Unauthorized"""
        return JsonResponse({
            'error': 'No autenticat',
            'message': message
        }, status=status.HTTP_401_UNAUTHORIZED)
