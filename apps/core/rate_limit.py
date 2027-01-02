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
BLOCKED_MESSAGE = "Hem detectat un ús automatitzat i l'accés queda aturat una estona"
ADMIN_FACTOR = 5


class Bucket(NamedTuple):
    capacity: int
    refill: float


BUCKETS = {
    'read': Bucket(300, 0.5),
    'write': Bucket(30, 2),
    'catalog': Bucket(10, 180),
    'upload_confirm': Bucket(10, 60),
    'upload_intent': Bucket(20, 30),
    'elevation': Bucket(15, 60),
    'content': Bucket(20, 60),
    'review_queue': Bucket(10, 360),
    'account': Bucket(10, 60),
    'signup': Bucket(20, 180),
    'health': Bucket(30, 2),
    'docs': Bucket(20, 30),
}
TOTAL = Bucket(10_000, 40)
PHOTOS = Bucket(200, 300)
VIDEO_COST = 10
IP_GATE = Bucket(600, 0.2)
ANONYMOUS = Bucket(1200, 0.5)
ANONYMOUS_CATALOG = Bucket(300, 30)
SHARED_BY_IP = {'catalog', 'elevation', 'upload_intent', 'upload_confirm', 'content', 'review_queue'}
SHARED_FACTOR = 10

STRIKES = 300
STRIKES_WINDOW = 600
UPLOAD_STRIKES = 5
IP_FACTOR = 3
BLOCK_HOURS = (1, 24, 30 * 24)
OFFENCES_TTL = 30 * 86400
BLOCKED_ACCOUNTS_PER_IP = 3
NEVER_BLOCKED = {('DELETE', 'user_detail')}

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
    ('GET', 'user_data_export'): 'account',
    ('GET', 'health_check'): 'health',
    ('GET', 'schema-json'): 'docs',
    ('GET', 'schema-swagger-ui'): 'docs',
    ('GET', 'schema-redoc'): 'docs',
}
IP_ONLY = {'signup'}
MAX_USERS_PER_REQUEST = 50


def bucket_for(method, url_name):
    method = 'GET' if method == 'HEAD' else method
    return ROUTES.get((method, url_name)) or ('read' if method == 'GET' else 'write')


def _request_cost(request, url_name):
    if url_name != 'users_collection' or request.method not in ('GET', 'HEAD'):
        return 1
    uids = sum(value.count(',') + 1 for value in request.GET.getlist('uids'))
    return min(max(uids, 1), MAX_USERS_PER_REQUEST)


_TAKE = """
local now, values, full = tonumber(ARGV[1]), redis.call('MGET', unpack(KEYS)), {}
if tonumber(values[1] or 0) > now then return {-1, values[1]} end
for i = 2, #KEYS do
  local at = math.max(tonumber(values[i] or 0), now)
  if at + tonumber(ARGV[2 * i - 2]) - now > tonumber(ARGV[2 * i - 1]) then return {i - 1, string.format('%.0f', at)} end
  full[i - 1] = string.format('%.0f', at + tonumber(ARGV[2 * i - 2]))
end
for i = 2, #KEYS do redis.call('SET', KEYS[i], full[i - 1], 'PX', string.format('%.0f', full[i - 1] - now)) end
return {0, unpack(full)}
"""
_BLOCK = """
local count = redis.call('INCR', KEYS[2])
redis.call('EXPIRE', KEYS[2], ARGV[2])
local ms = tonumber(ARGV[2 + math.min(count, #ARGV - 2)])
redis.call('SET', KEYS[1], string.format('%.0f', tonumber(ARGV[1]) + ms), 'PX', string.format('%.0f', ms))
return count
"""
_TIMEOUT = 1
_PAUSE = 30
_RECHECK = 60
_MAX_LOCAL_KEYS = 10_000

_lock = threading.Lock()
_local = {}
_blocks = {}
_strikes = {}
_alerts = {}
_session = None
_paused_until = 0.0


class Charge(NamedTuple):
    key: str
    bucket: Bucket
    cost: int = 1

    @property
    def interval(self):
        return int(self.bucket.refill * 1000)

    @property
    def window(self):
        return self.bucket.capacity * self.interval

    def wait(self, full_at, now):
        return max(1, math.ceil((full_at + self.cost * self.interval - self.window - now) / 1000))

    def fits(self, full_at, now):
        return full_at + self.cost * self.interval - now <= self.window


class Rejection(NamedTuple):
    seconds: int
    charge: Charge | None = None


def reset():
    global _session, _paused_until
    with _lock:
        for state in (_local, _blocks, _strikes, _alerts):
            state.clear()
        _session, _paused_until = None, 0.0


def _now():
    return int(time.time() * 1000)


def _put(state, key, value, expires):
    if len(state) >= _MAX_LOCAL_KEYS and key not in state:
        now = _now()
        for old in [k for k, v in state.items() if expires(v) <= now]:
            del state[old]
        if len(state) >= _MAX_LOCAL_KEYS:
            for old in sorted(state, key=lambda k: expires(state[k]))[:max(1, len(state) // 2)]:
                del state[old]
    state[key] = value


def _remember(key, full_at):
    _put(_local, key, max(full_at, _local.get(key, 0)), lambda value: value)


def _upstash(*command):
    global _session, _paused_until
    url, token = settings.UPSTASH_REDIS_REST_URL, settings.UPSTASH_REDIS_REST_TOKEN
    if not url or not token or time.monotonic() < _paused_until:
        return None
    try:
        if _session is None:
            _session = requests.Session()
        response = _session.post(url, json=list(command), timeout=_TIMEOUT,
                                 headers={'Authorization': f'Bearer {token}'})
        response.raise_for_status()
        return response.json()['result']
    except Exception as exc:
        _paused_until = time.monotonic() + _PAUSE
        logger.warning('Upstash no disponible (%s): límit de peticions en memòria durant %s s',
                       type(exc).__name__, _PAUSE)
        return None


def _first_empty(charges, now):
    for charge in charges:
        full_at = max(_local.get(charge.key, 0), now)
        if not charge.fits(full_at, now):
            return Rejection(charge.wait(full_at, now), charge)
    return None


def _take_local(charges, now):
    rejection = _first_empty(charges, now)
    if not rejection:
        for charge in charges:
            _remember(charge.key, max(_local.get(charge.key, 0), now) + charge.cost * charge.interval)
    return rejection


def take_local(charge):
    with _lock:
        return _take_local([charge], _now())


def take(charges, block_key):
    now = _now()
    with _lock:
        until, checked = _blocks.get(block_key, (0, 0))
        if until > now and now - checked < _RECHECK * 1000:
            return Rejection(math.ceil((until - now) / 1000))
        rejection = until <= now and _first_empty(charges, now)
    if rejection:
        return rejection

    args = [value for charge in charges for value in (charge.cost * charge.interval, charge.window)]
    result = _upstash('EVAL', _TAKE, 1 + len(charges), block_key, *(charge.key for charge in charges), now, *args)
    with _lock:
        if result is None:
            if until > now:
                return Rejection(math.ceil((until - now) / 1000))
            return _take_local(charges, now)
        index, *values = map(int, result)
        if index < 0:
            _put(_blocks, block_key, (values[0], now), lambda value: value[0])
            return Rejection(max(1, math.ceil((values[0] - now) / 1000)))
        _blocks.pop(block_key, None)
        if index:
            charge = charges[index - 1]
            _remember(charge.key, values[0])
            return Rejection(charge.wait(values[0], now), charge)
        for charge, full_at in zip(charges, values):
            _remember(charge.key, full_at)
    return None


def _strike(block_key, weight, limit):
    now = _now()
    with _lock:
        count, until = _strikes.get(block_key, (0, 0))
        if until <= now:
            count, until = 0, now + STRIKES_WINDOW * 1000
        count += weight
        _put(_strikes, block_key, (count, until), lambda value: value[1])
        if count < limit:
            return False
        del _strikes[block_key]
        return True


def _block(identity):
    now = _now()
    count = _upstash('EVAL', _BLOCK, 2, _key('block', identity), _key('blocks', identity), now, OFFENCES_TTL,
                     *(hours * 3_600_000 for hours in BLOCK_HOURS)) or 1
    hours = BLOCK_HOURS[min(count, len(BLOCK_HOURS)) - 1]
    with _lock:
        _put(_blocks, _key('block', identity), (now + hours * 3_600_000, now), lambda value: value[0])
    logger.warning('Bloqueig automàtic: %s, %s h (en porta %s en 30 dies)', identity.split(':')[0], hours, count)
    return hours, count


def _block_user(uid, ip, reason):
    hours, count = _block(f'uid:{uid}')
    accounts = _key('blocked_accounts', f'ip:{ip}')
    blocked = _upstash('EVAL', "redis.call('SADD', KEYS[1], ARGV[1]) redis.call('EXPIRE', KEYS[1], 86400) "
                               "return redis.call('SCARD', KEYS[1])", 1, accounts, _key('block', f'uid:{uid}'))
    if (blocked or 0) >= BLOCKED_ACCOUNTS_PER_IP:
        _block(f'ip:{ip}')
    _audit_block(uid, {'hours': hours, 'count': count, 'bucket': reason})


def _audit_block(uid, metadata):
    from apps.accounts import selectors
    from apps.audit import services as audit
    from apps.core.rls import system_context
    try:
        with system_context():
            if selectors.get_user(uid) is None:
                return
        audit.audit_log_service.log('system', audit.ACTION_USER_RATE_BLOCKED, 'user', uid, metadata)
    except Exception as exc:
        logger.error("Bloqueig automàtic: no s'ha pogut apuntar a l'auditoria (%s)", type(exc).__name__)


class UpstashUnavailable(Exception):
    pass


def _upstash_or_fail(*command):
    result = _upstash(*command)
    if result is None:
        raise UpstashUnavailable()
    return result


def blocked_until(uids):
    uids = list(uids)
    if not uids:
        return {}
    values = _upstash_or_fail('MGET', *(_key('block', f'uid:{uid}') for uid in uids))
    return {uid: int(value) for uid, value in zip(uids, values) if value}


def unblock(uid):
    return bool(_upstash_or_fail('DEL', _key('block', f'uid:{uid}'), _key('blocks', f'uid:{uid}')))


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
    digest = hmac.new(settings.SECRET_KEY.encode(), identity.encode(), hashlib.sha256).hexdigest()
    return f'rl:{name}:{digest[:32]}'


def _reject(code, message, status, seconds):
    response = JsonResponse({**coded_error(code, message), 'retry_after': seconds}, status=status)
    response['Retry-After'] = str(seconds)
    return response


def _too_many(seconds):
    return _reject('rate_limited', MESSAGE, 429, seconds)


def _scaled(bucket, factor):
    return Bucket(bucket.capacity * factor, bucket.refill / factor)


def _alert(name):
    now = _now()
    with _lock:
        if _alerts.get(name, 0) > now:
            return
        _alerts[name] = now + 60_000
    logger.error("Possible atac repartit entre moltes IP: s'ha buidat el cubell comú `%s`", name)


class _Caller:
    def __init__(self, request, ip_only=False):
        uid = getattr(request, 'user_uid', None)
        self.ip = client_ip(request)
        self.anonymous = not uid
        self.uid = None if ip_only else uid
        self.is_admin = bool(self.uid) and is_admin_claims(getattr(request, 'user_claims', None))
        self.identity = f'uid:{self.uid}' if self.uid else f'ip:{self.ip}'

    def rejected(self, name):
        if self.is_admin:
            return
        weight = UPLOAD_STRIKES if name in ('upload_intent', 'upload_confirm', 'photos') else 1
        if not _strike(_key('block', self.identity), weight, STRIKES if self.uid else STRIKES * IP_FACTOR):
            return
        if self.uid:
            _block_user(self.uid, self.ip, name)
        else:
            _block(self.identity)


def _charge_gate(request, cost=1):
    caller = _Caller(request, ip_only=True)
    rejection = take_local(Charge(_key('gate', caller.identity), IP_GATE, cost))
    if rejection is None:
        return None
    caller.rejected('gate')
    return _too_many(rejection.seconds)


class IpGateMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.RATE_LIMIT_ENABLED and request.method != 'OPTIONS':
            if (rejected := _charge_gate(request)) is not None:
                return rejected
        return self.get_response(request)


class RateLimitMiddleware:
    """
    Va després de `FirebaseAuthenticationMiddleware` (necessita l'UID verificat). `process_view` s'executa abans
    d'obrir la transacció d'`ATOMIC_REQUESTS`: una petició rebutjada no toca Postgres.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, *_view):
        if not settings.RATE_LIMIT_ENABLED or request.method == 'OPTIONS':
            return None
        url_name = request.resolver_match.url_name
        name = bucket_for(request.method, url_name)
        caller = _Caller(request, ip_only=name in IP_ONLY)
        is_open = caller.anonymous and name not in ('health', 'docs')
        if is_open and (rejection := take_local(Charge('rl:anonymous', ANONYMOUS))):
            _alert('anonymous')
            return _too_many(rejection.seconds)

        cost = _request_cost(request, url_name)
        if cost > 1 and (rejected := _charge_gate(request, cost - 1)) is not None:
            return rejected
        bucket = _scaled(BUCKETS[name], ADMIN_FACTOR) if caller.is_admin else BUCKETS[name]
        charges = [Charge(_key(name, caller.identity), bucket, cost)]
        shared = None
        if not caller.is_admin:
            total = TOTAL if caller.uid else _scaled(TOTAL, IP_FACTOR)
            charges.append(Charge(_key('total', caller.identity), total, cost))
            if caller.uid and name in SHARED_BY_IP:
                charges.append(Charge(_key(f'{name}_ip', f'ip:{caller.ip}'), _scaled(BUCKETS[name], SHARED_FACTOR)))
        if is_open and name == 'catalog':
            shared = Charge('rl:anonymous_catalog', ANONYMOUS_CATALOG)
            charges.append(shared)

        can_block = not caller.is_admin and (request.method, url_name) not in NEVER_BLOCKED
        rejection = take(charges, _key('block', caller.identity) if can_block else 'rl:block:-')
        if rejection is None:
            return None
        if rejection.charge is None:
            return _reject('temporarily_blocked', BLOCKED_MESSAGE, 403, rejection.seconds)
        if shared and rejection.charge == shared:
            _alert('anonymous_catalog')
        elif rejection.charge in charges[:2]:
            caller.rejected(name)
        return _too_many(rejection.seconds)


def charge_photos(request, content_types):
    caller = _Caller(request)
    if not settings.RATE_LIMIT_ENABLED or caller.is_admin:
        return None
    cost = sum(VIDEO_COST if content_type.startswith('video/') else 1 for content_type in content_types)
    rejection = take([Charge(_key('photos', caller.identity), PHOTOS, cost)], _key('block', caller.identity))
    if rejection is None:
        return None
    if rejection.charge is None:
        return _reject('temporarily_blocked', BLOCKED_MESSAGE, 403, rejection.seconds)
    caller.rejected('photos')
    return _too_many(rejection.seconds)
