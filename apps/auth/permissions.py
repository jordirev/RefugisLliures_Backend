"""
Permisos personalitzats per a l'API
"""
from rest_framework import permissions

from apps.core.rls_hook import is_admin_claims


# Helper per a comprovar si l'usuari és admin
def is_firebase_admin(request):
    """
    Comprova si l'usuari autenticat és un administrador mitjançant custom claims. Un admin bloquejat per moderació
    conserva el claim, però aquí ja no compta com a admin (només es consulta la BD si el token porta el rol).
    """
    # Els claims del middleware o, si no hi són, els de l'objecte user
    claims = getattr(request, 'user_claims', None) or getattr(request.user, 'claims', None)
    return is_admin_claims(claims) and not is_blocked(request)


class IsSameUser(permissions.BasePermission):
    """
    Permís que comprova si l'usuari autenticat està accedint a les seves pròpies dades
    basant-se en el paràmetre 'uid' de la URL
    """
    
    def has_permission(self, request, view):
        """
        Comprova si l'usuari autenticat està accedint a les seves pròpies dades
        """
        # Comprova que l'usuari està autenticat
        if not request.user or not hasattr(request.user, 'is_authenticated') or not request.user.is_authenticated:
            return False
        
        # Sense UID a la URL no hi ha res amb què comparar: es denega
        url_uid = view.kwargs.get('uid')
        return bool(url_uid) and url_uid == request.user.uid


class IsFirebaseAdmin(permissions.BasePermission):
    """
    Permís que només permet accés als usuaris administradors de Firebase.
    Utilitza els Custom Claims de Firebase Auth per determinar si un usuari és admin.
    Un usuari és administrador si té el custom claim 'role' amb valor 'admin'.
    """
    
    def has_permission(self, request, view):
        """
        Comprova si l'usuari autenticat és un administrador mitjançant custom claims
        """
        # Comprova que l'usuari està autenticat
        if not request.user or not hasattr(request.user, 'is_authenticated') or not request.user.is_authenticated:
            return False
        
        return is_firebase_admin(request)


# ========== Edat i bloqueig (feature images) ==========

from rest_framework import exceptions as drf_exceptions

ERROR_CODE_AGE_NOT_CONFIRMED = 'age_not_confirmed'
ERROR_CODE_USER_BLOCKED = 'user_blocked'
ERROR_CODE_PROFILE_REQUIRED = 'profile_required'


def coded_error(code: str, message: str) -> dict:
    """Cos d'error amb codi explícit: {error: code, code: code, message: text}"""
    return {'error': code, 'code': code, 'message': message}


def _request_uid(request):
    uid = getattr(request, 'user_uid', None)
    if not uid:
        uid = getattr(getattr(request, 'user', None), 'uid', None)
    return uid if isinstance(uid, str) else None


def actor(request):
    """Qui fa la petició: `(uid, és admin)`."""
    return getattr(request, 'user_uid', None), is_firebase_admin(request)


def get_user_for_permissions(uid):
    """Fila de `users.users` de PostgreSQL (la RLS del context de la petició la deixa veure). 1 consulta; sense cache."""
    if not uid:
        return None
    from apps.accounts import selectors
    return selectors.get_user(uid)


_UNSET = object()


def _request_account(request):
    """
    Usuari (`UserAccount` o `None`) de la petició, llegit **una sola vegada** per petició encara que hi hagi
    `HasProfile` + `IsNotBlocked` + `IsAgeConfirmed` (§7.3.6). La cau viu a l'objecte `request`.
    """
    uid = _request_uid(request)
    cached = getattr(request, '_account_cache', _UNSET)
    if cached is not _UNSET and cached[0] == uid:
        return cached[1]
    user = get_user_for_permissions(uid)
    request._account_cache = (uid, user)
    return user


def is_blocked(request) -> bool:
    """Si el compte de la petició està bloquejat per moderació (llegit un sol cop per petició)."""
    return getattr(_request_account(request), 'is_blocked', False) is True


def _is_authenticated(request) -> bool:
    return bool(request.user and getattr(request.user, 'is_authenticated', False))


class HasProfile(permissions.BasePermission):
    """
    Requereix que l'usuari autenticat tingui fila a `users.users` (el perfil es crea amb `POST /users/`).
    Falla amb 403 {error: 'profile_required'}. Va just després d'`IsAuthenticated` a tot endpoint autenticat
    llevat de `POST /users/`.
    """

    def has_permission(self, request, view):
        if not _is_authenticated(request):
            return False
        if _request_account(request) is None:
            raise drf_exceptions.PermissionDenied(coded_error(
                ERROR_CODE_PROFILE_REQUIRED, "Cal crear el perfil d'usuari abans d'usar l'aplicació."))
        return True


class IsNotBlocked(permissions.BasePermission):
    """
    Denega l'accés als usuaris bloquejats per moderació (users.users.is_blocked).
    Falla amb 403 {error: 'user_blocked'}.
    """

    def has_permission(self, request, view):
        # L'autenticació la comprova IsAuthenticated (va abans a la llista); aquí només el bloqueig
        if not _request_uid(request):
            return _is_authenticated(request)
        if is_blocked(request):
            raise drf_exceptions.PermissionDenied(coded_error(
                ERROR_CODE_USER_BLOCKED,
                "El teu compte està bloquejat per incompliment de les normes de la comunitat."
            ))
        return True


class IsAgeConfirmed(permissions.BasePermission):
    """
    Requereix que l'usuari hagi confirmat que té 16 anys o més (users.users.age_confirmed_at).
    Falla amb 403 {error: 'age_not_confirmed'}.
    """

    def has_permission(self, request, view):
        if not _is_authenticated(request):
            return False
        user = _request_account(request)
        if user is None or not getattr(user, 'age_confirmed_at', None):
            raise drf_exceptions.PermissionDenied(coded_error(
                ERROR_CODE_AGE_NOT_CONFIRMED,
                "Cal confirmar l'edat abans de pujar o denunciar contingut."
            ))
        return True


class ContentWritePermissionsMixin:
    """
    Decisió del PO (26/10): tota escriptura de contingut (`write_methods`) exigeix, a més de `permission_classes`,
    `IsNotBlocked` i `IsAgeConfirmed` (després d'`HasProfile`). GET i DELETE no: un usuari bloquejat o sense edat
    confirmada pot llegir i esborrar el seu contingut (RGPD). La vista declara `permission_classes` i els seus
    `write_methods` (un mètode que no té i no hi és dona 405, no 403).
    """
    write_methods = ('POST', 'PUT', 'PATCH')

    def get_permissions(self):
        classes = list(self.permission_classes)
        if self.request is not None and self.request.method in self.write_methods:
            classes += [IsNotBlocked, IsAgeConfirmed]
        return [permission() for permission in classes]
