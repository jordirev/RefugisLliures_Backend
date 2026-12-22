"""
Autenticació de Django REST Framework amb Firebase Auth
"""
from rest_framework import authentication
from rest_framework import exceptions


class FirebaseUser:
    """Usuari mínim compatible amb DRF, construït només a partir d'un token verificat."""
    is_authenticated = True
    is_active = True
    is_anonymous = False
    is_staff = False              # `/admin/` de Django el llegeix: cap usuari de Firebase hi té accés

    def __init__(self, uid, claims):
        self.uid = uid
        self.claims = claims


class FirebaseAuthentication(authentication.BaseAuthentication):
    """
    Passa a DRF l'usuari que ja ha verificat `FirebaseAuthenticationMiddleware`, l'únic lloc on es verifica el token.
    """

    def authenticate(self, request):
        """
        Returns:
            tuple: (user, claims) si el middleware ha verificat el token; None si no hi ha header Authorization
        """
        claims = getattr(request, 'firebase_user', None)
        if claims is not None:
            return FirebaseUser(request.user_uid, claims), claims

        # Header present però no verificat (mal format en una ruta exclosa del middleware): mai com a anònim.
        if request.META.get('HTTP_AUTHORIZATION'):
            raise exceptions.AuthenticationFailed('Format del token invàlid')
        return None

    def authenticate_header(self, request):
        """
        Retorna el valor del header WWW-Authenticate en cas d'error d'autenticació
        """
        return 'Bearer realm="api"'
