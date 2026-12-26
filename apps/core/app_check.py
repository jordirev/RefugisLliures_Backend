"""
Firebase App Check: les operacions que creen comptes o contingut han de venir de l'app autèntica
(docs/flows/15-app-check.md).

`APP_CHECK_MODE`: `off` no comprova res, `observe` només apunta al log el que es rebutjaria i `enforce` ho rebutja amb un
403 `app_check_failed`. No substitueix la sessió ni els permisos: diu des d'on es crida, no qui crida.
"""
import logging

from django.conf import settings
from django.http import JsonResponse
from firebase_admin import app_check
from jwt.exceptions import PyJWKClientConnectionError, PyJWTError

from apps.auth.permissions import coded_error

logger = logging.getLogger(__name__)

OFF, OBSERVE, ENFORCE = MODES = ('off', 'observe', 'enforce')
HEADER = 'X-Firebase-AppCheck'
MESSAGE = "No s'ha pogut comprovar que la petició ve de l'app. Actualitza-la i torna-ho a provar"

# Rutes que només pot cridar l'app, sempre amb POST. Consultar els refugis i la resta de lectures queda obert.
PROTECTED = frozenset({
    'users_collection',
    'media_upload_intents',
    'media_upload_intents_confirm',
    'refuge_proposal_collection',
    'doubt_list',
    'answer_list',
    'answer_reply',
    'experience_list',
    'renovation_list',
    'media_reports',
    'text_reports',
})


def problem(token):
    """Per què no val el token (`missing`, `invalid` o `unavailable`), o None si és bo."""
    if not token:
        return 'missing'
    try:
        app_check.verify_token(token)
    except PyJWKClientConnectionError:          # no s'han pogut baixar les claus públiques de Google
        return 'unavailable'
    except (ValueError, PyJWTError):
        return 'invalid'
    return None


class AppCheckMiddleware:
    """Va després del límit de peticions: comprovar un token pot voler una crida a Google."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, *_view):
        mode, name = settings.APP_CHECK_MODE, request.resolver_match.url_name
        if mode == OFF or request.method != 'POST' or name not in PROTECTED:
            return None
        reason = problem(request.headers.get(HEADER))
        if not reason:
            return None
        # Sense el token ni el text de l'error: els escriu qui crida
        logger.warning('App Check (%s): %s a %s', mode, reason, name)
        if mode == OBSERVE:
            return None
        return JsonResponse(coded_error('app_check_failed', MESSAGE), status=403)
