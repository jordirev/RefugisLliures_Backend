from rest_framework import authentication
from rest_framework import exceptions


class FirebaseUser:
    is_authenticated = True
    is_active = True
    is_anonymous = False
    is_staff = False              # `/admin/` de Django el llegeix: cap usuari de Firebase hi té accés

    def __init__(self, uid, claims):
        self.uid = uid
        self.claims = claims


class FirebaseAuthentication(authentication.BaseAuthentication):
    def authenticate(self, request):
        claims = getattr(request, 'firebase_user', None)
        if claims is not None:
            return FirebaseUser(request.user_uid, claims), claims

        if request.META.get('HTTP_AUTHORIZATION'):
            raise exceptions.AuthenticationFailed('Format del token invàlid')
        return None

    def authenticate_header(self, request):
        return 'Bearer realm="api"'
