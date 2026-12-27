from rest_framework import permissions

from apps.core.rls_hook import is_admin_claims


def is_firebase_admin(request):
    claims = getattr(request, 'user_claims', None) or getattr(request.user, 'claims', None)
    return is_admin_claims(claims) and not is_blocked(request)


class IsSameUser(permissions.BasePermission):
    def has_permission(self, request, view):
        if not request.user or not hasattr(request.user, 'is_authenticated') or not request.user.is_authenticated:
            return False
        
        url_uid = view.kwargs.get('uid')
        return bool(url_uid) and url_uid == request.user.uid


class IsFirebaseAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        if not request.user or not hasattr(request.user, 'is_authenticated') or not request.user.is_authenticated:
            return False
        
        return is_firebase_admin(request)


from rest_framework import exceptions as drf_exceptions

ERROR_CODE_AGE_NOT_CONFIRMED = 'age_not_confirmed'
ERROR_CODE_USER_BLOCKED = 'user_blocked'
ERROR_CODE_PROFILE_REQUIRED = 'profile_required'


def coded_error(code: str, message: str) -> dict:
    return {'error': code, 'code': code, 'message': message}


def _request_uid(request):
    uid = getattr(request, 'user_uid', None)
    if not uid:
        uid = getattr(getattr(request, 'user', None), 'uid', None)
    return uid if isinstance(uid, str) else None


def actor(request):
    return getattr(request, 'user_uid', None), is_firebase_admin(request)


def get_user_for_permissions(uid):
    if not uid:
        return None
    from apps.accounts import selectors
    return selectors.get_user(uid)


_UNSET = object()


def _request_account(request):
    uid = _request_uid(request)
    cached = getattr(request, '_account_cache', _UNSET)
    if cached is not _UNSET and cached[0] == uid:
        return cached[1]
    user = get_user_for_permissions(uid)
    request._account_cache = (uid, user)
    return user


def is_blocked(request) -> bool:
    return getattr(_request_account(request), 'is_blocked', False) is True


def _is_authenticated(request) -> bool:
    return bool(request.user and getattr(request.user, 'is_authenticated', False))


class HasProfile(permissions.BasePermission):
    def has_permission(self, request, view):
        if not _is_authenticated(request):
            return False
        if _request_account(request) is None:
            raise drf_exceptions.PermissionDenied(coded_error(
                ERROR_CODE_PROFILE_REQUIRED, "Cal crear el perfil d'usuari abans d'usar l'aplicació."))
        return True


class IsNotBlocked(permissions.BasePermission):
    def has_permission(self, request, view):
        if not _request_uid(request):
            return _is_authenticated(request)
        if is_blocked(request):
            raise drf_exceptions.PermissionDenied(coded_error(
                ERROR_CODE_USER_BLOCKED,
                "El teu compte està bloquejat per incompliment de les normes de la comunitat."
            ))
        return True


class IsAgeConfirmed(permissions.BasePermission):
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
    write_methods = ('POST', 'PUT', 'PATCH')

    def get_permissions(self):
        classes = list(self.permission_classes)
        if self.request is not None and self.request.method in self.write_methods:
            classes += [IsNotBlocked, IsAgeConfirmed]
        return [permission() for permission in classes]
