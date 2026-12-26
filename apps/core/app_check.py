"""
Firebase App Check: crear comptes o contingut i moderar ha de venir de l'app autèntica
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

# Rutes que només pot cridar l'app: crear comptes i contingut, i tota la moderació. La resta (consultar refugis,
# preferits, esborrar...) queda oberta a qualsevol client.
PROTECTED = frozenset({
    ('POST', 'users_collection'),
    ('POST', 'media_upload_intents'),
    ('POST', 'media_upload_intents_confirm'),
    ('POST', 'doubt_list'),
    ('POST', 'answer_list'),
    ('POST', 'answer_reply'),
    ('POST', 'experience_list'),
    ('POST', 'renovation_list'),
    ('POST', 'refuge_visit_detail'),
    ('PATCH', 'refuge_visit_detail'),
    ('POST', 'refuge_proposal_collection'),
    # Moderació
    ('POST', 'refuge_proposal_approve'),
    ('POST', 'refuge_proposal_reject'),
    ('POST', 'media_reports'),
    ('POST', 'text_reports'),
    ('GET', 'admin_media_reports'),
    ('PATCH', 'admin_media_report_detail'),
    ('GET', 'admin_text_reports'),
    ('PATCH', 'admin_text_report_detail'),
    ('GET', 'user_moderation_notices'),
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
        method = 'GET' if request.method == 'HEAD' else request.method
        if mode == OFF or (method, name) not in PROTECTED:
            return None
        reason = problem(request.headers.get(HEADER))
        if not reason:
            return None
        # Sense el token ni el text de l'error: els escriu qui crida
        logger.warning('App Check (%s): %s a %s', mode, reason, name)
        if mode == OBSERVE:
            return None
        return JsonResponse(coded_error('app_check_failed', MESSAGE), status=403)
