"""
Límit de peticions amb *token bucket* (docs/flows/14-rate-limiting.md).

Cada usuari (o IP, si no hi ha sessió) té un cubell per tipus d'operació. Una petició en gasta una fitxa i les fitxes
tornen **de mica en mica**, una cada `refill` segons. Amb el cubell buit, la resposta és 429 `rate_limited`.

El cubell es desa com un sol número: l'instant en què tornarà a ser ple (`full_at`, en ms). Li falten
`(full_at - ara) / refill` fitxes, i la clau caduca sola quan és ple.

L'estat compartit és a Upstash (Redis per HTTP). Cada procés en recorda l'última còpia, i això serveix per a dues coses:
un cubell que ja se sap buit es rebutja sense gastar cap comanda d'Upstash i, si Upstash no respon o no està configurat,
el límit continua funcionant en memòria. Un error d'Upstash mai fa fallar una petició.
"""
import hashlib
import hmac
import ipaddress
import logging
import math
import threading
import time
from typing import NamedTuple

import requests
from django.conf import settings
from django.http import JsonResponse

from apps.auth.permissions import coded_error
from apps.core.rls_hook import is_admin_claims

logger = logging.getLogger(__name__)

MESSAGE = 'Has fet massa peticions seguides. Espera una mica i torna-ho a provar'
ADMIN_FACTOR = 5                    # els admins revisen i importen molt més que un usuari


class Bucket(NamedTuple):
    capacity: int                   # peticions seguides amb el cubell ple
    refill: float                   # segons per recuperar-ne una


BUCKETS = {
    'read': Bucket(120, 1),
    'write': Bucket(30, 2),
    # La llista sencera són uns 415 KB comprimits i Render n'inclou 5 GB al mes
    'catalog': Bucket(10, 180),
    # Recodifica fotos i vídeos: fins a uns 25 s d'un sol worker
    'upload_confirm': Bucket(10, 60),
    'upload_intent': Bucket(20, 30),
    # Espera fins a 5 s un proveïdor extern
    'elevation': Bucket(15, 60),
    # Textos que veu tothom
    'content': Bucket(20, 60),
    # Omplen la cua de revisió dels admins; una denúncia pot amagar una foto tota sola
    'review_queue': Bucket(10, 360),
    # Dades i esborrat del compte
    'account': Bucket(10, 60),
    # Per IP: qui crea comptes en massa té un UID nou cada cop
    'signup': Bucket(20, 180),
    # Desperta Postgres sense sessió
    'health': Bucket(30, 2),
    'docs': Bucket(20, 30),
}

ROUTES = {
    ('GET', 'refugi_lliure_collection'): 'catalog',
    ('GET', 'refugi_elevation'): 'elevation',
    ('POST', 'media_upload_intents'): 'upload_intent',
    ('POST', 'media_upload_intents_confirm'): 'upload_confirm',
    ('POST', 'refuge_proposal_collection'): 'review_queue',
    ('POST', 'media_reports'): 'review_queue',
    ('POST', 'text_reports'): 'review_queue',
    ('POST', 'doubt_list'): 'content',
    ('POST', 'answer_list'): 'content',
    ('POST', 'answer_reply'): 'content',
    ('POST', 'experience_list'): 'content',
    ('POST', 'renovation_list'): 'content',
    ('POST', 'users_collection'): 'signup',
    ('PATCH', 'user_detail'): 'account',
    ('DELETE', 'user_detail'): 'account',
    ('DELETE', 'user_avatar'): 'account',
    ('PATCH', 'user_age_confirmation'): 'account',
    ('GET', 'health_check'): 'health',
    ('GET', 'schema-json'): 'docs',
    ('GET', 'schema-swagger-ui'): 'docs',
    ('GET', 'schema-redoc'): 'docs',
}
IP_ONLY = {'signup'}


def bucket_for(method, url_name):
    """Nom del cubell d'una ruta. Una ruta nova sense entrada a `ROUTES` queda limitada amb `read` o `write`."""
    method = 'GET' if method == 'HEAD' else method
    return ROUTES.get((method, url_name)) or ('read' if method == 'GET' else 'write')


# ---------------------------------------------------------------- Estat

# Upstash cobra l'EVAL i cada `redis.call`: 3 comandes si passa i 2 si es rebutja.
_SCRIPT = """
local now, interval, window = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
local full_at = math.max(tonumber(redis.call('GET', KEYS[1]) or 0), now)
if full_at + interval - now > window then return {0, string.format('%.0f', full_at)} end
full_at = full_at + interval
redis.call('SET', KEYS[1], string.format('%.0f', full_at), 'PX', string.format('%.0f', full_at - now))
return {1, string.format('%.0f', full_at)}
"""
_TIMEOUT = 1                        # segons per connectar i per llegir
_PAUSE = 30                         # segons sense provar Upstash després d'un error
_MAX_LOCAL_KEYS = 10_000

_lock = threading.Lock()
_local = {}                         # clau -> full_at (ms)
_session = None
_paused_until = 0.0


def reset():
    """Oblida l'estat del procés (tests)."""
    global _session, _paused_until
    with _lock:
        _local.clear()
        _session, _paused_until = None, 0.0


def _remember(key, full_at, now):
    if len(_local) >= _MAX_LOCAL_KEYS:
        for old in [k for k, value in _local.items() if value <= now]:
            del _local[old]
        if len(_local) >= _MAX_LOCAL_KEYS:
            _local.clear()
    _local[key] = full_at


def _take_upstash(key, now, interval, window):
    """(permesa, full_at) segons Upstash, o None si no està configurat o no respon."""
    global _session, _paused_until
    url, token = settings.UPSTASH_REDIS_REST_URL, settings.UPSTASH_REDIS_REST_TOKEN
    if not url or not token or time.monotonic() < _paused_until:
        return None
    try:
        if _session is None:
            _session = requests.Session()           # manté la connexió TLS oberta entre peticions
        response = _session.post(url, json=['EVAL', _SCRIPT, 1, key, now, interval, window], timeout=_TIMEOUT,
                                 headers={'Authorization': f'Bearer {token}'})
        response.raise_for_status()
        allowed, full_at = response.json()['result']
        return bool(allowed), int(full_at)
    except Exception as exc:
        _paused_until = time.monotonic() + _PAUSE
        logger.warning('Upstash no disponible (%s): límit de peticions en memòria durant %s s',
                       type(exc).__name__, _PAUSE)
        return None


def take(key, bucket):
    """Gasta una fitxa. Retorna 0 si la petició passa, o els segons que cal esperar (mínim 1)."""
    now = int(time.time() * 1000)
    interval = int(bucket.refill * 1000)
    window = bucket.capacity * interval

    def wait(full_at):
        return max(1, math.ceil((full_at + interval - window - now) / 1000))

    with _lock:
        known = max(_local.get(key, 0), now)
    if known + interval - now > window:
        return wait(known)

    result = _take_upstash(key, now, interval, window)
    with _lock:
        if result is None:
            full_at = max(_local.get(key, 0), now)
            allowed = full_at + interval - now <= window
            result = allowed, full_at + interval if allowed else full_at
        allowed, full_at = result
        _remember(key, max(full_at, _local.get(key, 0)), now)
    return 0 if allowed else wait(full_at)


# ---------------------------------------------------------------- Identitat

def client_ip(request):
    """
    IP del client. `X-Forwarded-For` no serveix: el client en pot escriure el principi. La capçalera de confiança
    depèn de l'allotjament (`RATE_LIMIT_IP_HEADER`). Una IPv6 es redueix al /64, que és el que rep una sola línia.
    """
    raw = request.META.get(settings.RATE_LIMIT_IP_HEADER) or request.META.get('REMOTE_ADDR') or ''
    try:
        ip = ipaddress.ip_address(raw.strip())
    except ValueError:
        return 'desconeguda'
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


def _key(name, identity):
    """Sense dades personals a Upstash: la IP i l'UID hi van com a HMAC."""
    digest = hmac.new(settings.SECRET_KEY.encode(), identity.encode(), hashlib.sha256).hexdigest()
    return f'rl:{name}:{digest[:32]}'


class RateLimitMiddleware:
    """
    Va després de `FirebaseAuthenticationMiddleware` (necessita l'UID verificat). `process_view` s'executa abans
    d'obrir la transacció d'`ATOMIC_REQUESTS`: una petició rebutjada no toca Postgres.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not settings.RATE_LIMIT_ENABLED or request.method == 'OPTIONS':
            return None
        name = bucket_for(request.method, request.resolver_match.url_name)
        bucket = BUCKETS[name]
        uid = getattr(request, 'user_uid', None)
        if uid and name not in IP_ONLY:
            identity = f'uid:{uid}'
            if is_admin_claims(getattr(request, 'user_claims', None)):
                bucket = Bucket(bucket.capacity * ADMIN_FACTOR, bucket.refill / ADMIN_FACTOR)
        else:
            identity = f'ip:{client_ip(request)}'
        seconds = take(_key(name, identity), bucket)
        if not seconds:
            return None
        response = JsonResponse({**coded_error('rate_limited', MESSAGE), 'retry_after': seconds}, status=429)
        response['Retry-After'] = str(seconds)
        return response
