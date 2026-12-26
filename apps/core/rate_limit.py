"""
Límit de peticions amb *token bucket* i bloqueig automàtic de qui n'abusa (docs/flows/14-rate-limiting.md).

Cada usuari (o IP, si no hi ha sessió) té un cubell per tipus d'operació i un de total. Una petició en gasta una fitxa
de cada, i les fitxes tornen **de mica en mica**, una cada `refill` segons. Amb un cubell buit, la resposta és 429
`rate_limited`. Qui continua trucant molt després del 429 queda bloquejat una estona: 403 `temporarily_blocked`.

Un cubell es desa com un sol número: l'instant en què tornarà a ser ple (`full_at`, en ms). Li falten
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
BLOCKED_MESSAGE = "Hem detectat un ús automatitzat i l'accés queda aturat una estona"
ADMIN_FACTOR = 5                    # els admins revisen i importen molt més que un usuari


class Bucket(NamedTuple):
    capacity: int                   # peticions seguides amb el cubell ple
    refill: float                   # segons per recuperar-ne una


BUCKETS = {
    # Baixar una zona del mapa són quatre lectures per refugi, i n'hi ha de més de cent refugis
    'read': Bucket(300, 0.5),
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
# Tot el que fa un compte: baixar totes les zones un dia (unes 6.000) i, seguit, unes 2.000 peticions diàries
TOTAL = Bucket(10_000, 40)
# Fitxers que es demana pujar, no peticions: cada petició en pot portar 10. Un vídeo ocupa el worker molt més
PHOTOS = Bucket(200, 300)
VIDEO_COST = 10
# Tot el que ve d'una IP, també amb un token dolent o a una ruta que no existeix. Només en memòria
IP_GATE = Bucket(600, 0.2)
# Tot el trànsit sense sessió, de totes les IP juntes: és el que veu un atac repartit. Qui té sessió no hi compta
ANONYMOUS = Bucket(1200, 0.5)
ANONYMOUS_CATALOG = Bucket(300, 30)
# Operacions cares: una IP té el cubell de deu usuaris encara que hi entri amb molts comptes
SHARED_BY_IP = {'catalog', 'elevation', 'upload_intent', 'upload_confirm', 'content', 'review_queue'}
SHARED_FACTOR = 10

# Bloqueig automàtic: tants rebuigs en deu minuts. L'app espera el que diu `Retry-After` i no s'hi acosta
STRIKES = 300
STRIKES_WINDOW = 600
UPLOAD_STRIKES = 5                  # el que val un rebuig en pujar fotos
IP_FACTOR = 3                       # darrere d'una IP hi pot haver molta gent (xarxes mòbils)
BLOCK_HOURS = (1, 24, 30 * 24)      # primer cop, segon i següents
OFFENCES_TTL = 30 * 86400           # després d'aquest temps sense bloquejos es torna a començar
BLOCKED_ACCOUNTS_PER_IP = 3         # en un dia: la IP també queda bloquejada (sense sessió i per crear comptes)
# Un compte bloquejat encara es pot esborrar (RGPD)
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

# KEYS: el bloqueig i els cubells. ARGV: ara i, per cubell, el que costa la petició i el que hi cap (ms). O gasta de tots o
# de cap. Torna {0, full_at...} si passa, {i, full_at} si el cubell i és buit i {-1, fins quan} si està bloquejat.
# Upstash cobra l'EVAL i cada `redis.call`: 4 comandes amb dos cubells si passa i 2 si es rebutja.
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
# KEYS: bloqueig i nombre de bloquejos. ARGV: ara, caducitat del nombre (s) i les durades (ms)
_BLOCK = """
local count = redis.call('INCR', KEYS[2])
redis.call('EXPIRE', KEYS[2], ARGV[2])
local ms = tonumber(ARGV[2 + math.min(count, #ARGV - 2)])
redis.call('SET', KEYS[1], string.format('%.0f', tonumber(ARGV[1]) + ms), 'PX', string.format('%.0f', ms))
return count
"""
_TIMEOUT = 1                        # segons per connectar i per llegir
_PAUSE = 30                         # segons sense provar Upstash després d'un error
_RECHECK = 60                       # segons que es dona per bo un bloqueig sense tornar-lo a mirar (es pot haver tret)
_MAX_LOCAL_KEYS = 10_000

_lock = threading.Lock()
_local = {}                         # clau -> full_at (ms)
_blocks = {}                        # clau -> (fins quan, quan s'ha mirat) (ms)
_strikes = {}                       # clau -> (rebuigs, quan s'obliden) (ms)
_alerts = {}                        # cubell global -> quan es pot tornar a avisar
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
        """Segons fins que hi càpiga la petició (mínim 1)."""
        return max(1, math.ceil((full_at + self.cost * self.interval - self.window - now) / 1000))

    def fits(self, full_at, now):
        return full_at + self.cost * self.interval - now <= self.window


class Rejection(NamedTuple):
    seconds: int
    charge: Charge = None           # None: no és un cubell buit, és un bloqueig


def reset():
    """Oblida l'estat del procés (tests)."""
    global _session, _paused_until
    with _lock:
        for state in (_local, _blocks, _strikes, _alerts):
            state.clear()
        _session, _paused_until = None, 0.0


def _now():
    return int(time.time() * 1000)


def _put(state, key, value, expires):
    """
    Desa `value` sense passar de `_MAX_LOCAL_KEYS`. Si no hi cap ni traient el que ha caducat, en surt la meitat que
    caduca abans: buidar-ho tot deixaria esborrar els cubells buits a qui vingui amb moltes IP.
    """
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
    """Resultat d'una ordre d'Upstash, o None si no està configurat o no respon."""
    global _session, _paused_until
    url, token = settings.UPSTASH_REDIS_REST_URL, settings.UPSTASH_REDIS_REST_TOKEN
    if not url or not token or time.monotonic() < _paused_until:
        return None
    try:
        if _session is None:
            _session = requests.Session()           # manté la connexió TLS oberta entre peticions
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
    """Com `take`, però només en memòria: no gasta cap comanda d'Upstash."""
    with _lock:
        return _take_local([charge], _now())


def take(charges, block_key):
    """Gasta de tots els cubells, o de cap. Retorna None si la petició passa, o la `Rejection`."""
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


# ---------------------------------------------------------------- Bloqueig automàtic

def _strike(block_key, weight, limit):
    """Apunta un rebuig. Retorna True si amb aquest se'n passa el límit."""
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
    """Bloqueja una identitat, cada cop més estona. Retorna (hores, quants en porta)."""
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
    """Queda a l'auditoria qui s'ha bloquejat: a Upstash només n'hi ha un HMAC. Sense perfil no hi ha a qui apuntar-ho."""
    from apps.accounts import selectors             # aquí dins: aquestes apps importen `apps.core`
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
    """No es pot saber si hi ha cap bloqueig, ni treure'l."""


def _upstash_or_fail(*command):
    result = _upstash(*command)
    if result is None:
        raise UpstashUnavailable()
    return result


def blocked_until(uids):
    """{uid: fins quan (ms)} dels usuaris que ara estan bloquejats."""
    uids = list(uids)
    if not uids:
        return {}
    values = _upstash_or_fail('MGET', *(_key('block', f'uid:{uid}') for uid in uids))
    return {uid: int(value) for uid, value in zip(uids, values) if value}


def unblock(uid):
    """Treu el bloqueig d'un usuari i n'oblida els anteriors. Retorna si n'hi havia. L'API ho veu en un minut."""
    return bool(_upstash_or_fail('DEL', _key('block', f'uid:{uid}'), _key('blocks', f'uid:{uid}')))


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


def _reject(code, message, status, seconds):
    response = JsonResponse({**coded_error(code, message), 'retry_after': seconds}, status=status)
    response['Retry-After'] = str(seconds)
    return response


def _too_many(seconds):
    return _reject('rate_limited', MESSAGE, 429, seconds)


def _scaled(bucket, factor):
    return Bucket(bucket.capacity * factor, bucket.refill / factor)


def _alert(name):
    """Un cubell de tothom s'ha buidat: pot ser un atac repartit. Un avís cada minut, no un per petició."""
    now = _now()
    with _lock:
        if _alerts.get(name, 0) > now:
            return
        _alerts[name] = now + 60_000
    logger.error("Possible atac repartit entre moltes IP: s'ha buidat el cubell comú `%s`", name)


class _Caller:
    """Qui fa la petició: el compte, o la IP si no hi ha sessió (o si la ruta només mira la IP)."""

    def __init__(self, request, ip_only=False):
        uid = getattr(request, 'user_uid', None)
        self.ip = client_ip(request)
        self.anonymous = not uid
        self.uid = None if ip_only else uid
        self.is_admin = bool(self.uid) and is_admin_claims(getattr(request, 'user_claims', None))
        self.identity = f'uid:{self.uid}' if self.uid else f'ip:{self.ip}'

    def rejected(self, name):
        """Compta el rebuig i, si ja en són massa, bloqueja. Els admins no es bloquegen mai."""
        if self.is_admin:
            return
        weight = UPLOAD_STRIKES if name in ('upload_intent', 'upload_confirm', 'photos') else 1
        if not _strike(_key('block', self.identity), weight, STRIKES if self.uid else STRIKES * IP_FACTOR):
            return
        if self.uid:
            _block_user(self.uid, self.ip, name)
        else:
            _block(self.identity)


class IpGateMiddleware:
    """
    Va abans de `FirebaseAuthenticationMiddleware`: un token dolent i una ruta que no existeix també ocupen el worker, i
    no arriben a `RateLimitMiddleware`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.RATE_LIMIT_ENABLED and request.method != 'OPTIONS':
            caller = _Caller(request, ip_only=True)
            rejection = take_local(Charge(_key('gate', caller.identity), IP_GATE))
            if rejection:
                caller.rejected('gate')
                return _too_many(rejection.seconds)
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
        is_open = caller.anonymous and name not in ('health', 'docs')      # el monitoratge ha de seguir responent
        if is_open and (rejection := take_local(Charge('rl:anonymous', ANONYMOUS))):
            _alert('anonymous')
            return _too_many(rejection.seconds)

        bucket = _scaled(BUCKETS[name], ADMIN_FACTOR) if caller.is_admin else BUCKETS[name]
        charges = [Charge(_key(name, caller.identity), bucket)]
        shared = None
        if not caller.is_admin:
            total = TOTAL if caller.uid else _scaled(TOTAL, IP_FACTOR)
            charges.append(Charge(_key('total', caller.identity), total))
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
        elif rejection.charge in charges[:2]:       # el de la IP l'han pogut buidar altres comptes
            caller.rejected(name)
        return _too_many(rejection.seconds)


def charge_photos(request, content_types):
    """Gasta del cubell de fotos abans de donar les URL de pujada. Retorna el 429, o None si hi caben."""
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
