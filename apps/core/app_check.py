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
    ('POST', 'refuge_proposal_confirm'),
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
    if not token:
        return 'missing'
    try:
        app_check.verify_token(token)
    except PyJWKClientConnectionError:
        return 'unavailable'
    except (ValueError, PyJWTError):
        return 'invalid'
    return None


class AppCheckMiddleware:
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
        logger.warning('App Check (%s): %s a %s', mode, reason, name)
        if mode == OBSERVE:
            return None
        return JsonResponse(coded_error('app_check_failed', MESSAGE), status=403)
