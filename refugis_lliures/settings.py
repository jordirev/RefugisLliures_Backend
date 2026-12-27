import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
from corsheaders.defaults import default_headers
from decouple import config

BASE_DIR = Path(__file__).resolve().parent.parent

# GDAL/GEOS a Windows natiu (OSGeo4W). Django només cerca un rang fix de DLL (gdal301..gdal310 a la 5.2), així que
# fixem la DLL explícitament. OSGEO4W_ROOT permet una instal·lació en una altra ruta.
if os.name == 'nt':
    _osgeo_root = Path(os.getenv('OSGEO4W_ROOT') or Path.home() / 'AppData/Local/Programs/OSGeo4W')
    if (_osgeo_root / 'bin').is_dir():
        _osgeo_bin = _osgeo_root / 'bin'
        os.add_dll_directory(str(_osgeo_bin))
        os.environ['PATH'] = f"{_osgeo_bin};{os.environ.get('PATH', '')}"
        os.environ.setdefault('GDAL_DATA', str(_osgeo_root / 'apps/gdal/share/gdal'))
        os.environ.setdefault('PROJ_LIB', str(_osgeo_root / 'share/proj'))
        _gdal_dlls = sorted(_osgeo_bin.glob('gdal[0-9]*.dll'))
        if _gdal_dlls:
            GDAL_LIBRARY_PATH = str(_gdal_dlls[-1])
        if (_osgeo_bin / 'geos_c.dll').exists():
            GEOS_LIBRARY_PATH = str(_osgeo_bin / 'geos_c.dll')

def _env_flag(name):
    return (os.environ.get(name) or '').strip().lower() in ('true', '1', 'yes', 'on')


if _env_flag('RENDER') or _env_flag('PRODUCTION'):
    env_file = BASE_DIR / 'env' / '.env.production'
else:
    env_file = BASE_DIR / 'env' / '.env.development'

if env_file.exists():
    from decouple import Config, RepositoryEnv
    config = Config(RepositoryEnv(str(env_file)))
else:
    from decouple import config


SECRET_KEY = config('SECRET_KEY', default='test-secret-key-for-testing-only-not-secure')

DEBUG = config('DEBUG', default=True, cast=bool)

ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='*').split(',')


INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.gis',
    'django.contrib.postgres',
    'rest_framework',
    'corsheaders',
    'drf_yasg',
    'apps.core',
    'apps.accounts',
    'apps.refuges',
    'apps.visits',
    'apps.doubts',
    'apps.experiences',
    'apps.uploads',
    'apps.renovations',
    'apps.proposals',
    'apps.audit',
    'apps.moderation',
    'apps.idempotency',
    'apps.notifications',
    'apps.auth',
    'apps.health',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'apps.core.middleware.RequestBodyLimitMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.core.rate_limit.IpGateMiddleware',
    'apps.auth.middleware.FirebaseAuthenticationMiddleware',
    'apps.core.rate_limit.RateLimitMiddleware',
    'apps.core.app_check.AppCheckMiddleware',
    'apps.health.middleware.HealthDatabaseErrorMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'refugis_lliures.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'refugis_lliures.wsgi.application'


_LOCAL_DB_HOSTS = {'localhost', '127.0.0.1', '::1', 'host.docker.internal'}


def _postgres_database(url_vars, pooled, atomic_requests):
    from urllib.parse import urlparse, unquote, parse_qs

    name, url = next(((n, v) for n, v in ((n, config(n, default='')) for n in url_vars) if v), ('', ''))
    if not url:
        return None
    parsed = urlparse(url)
    host = parsed.hostname or ''
    db_name = parsed.path.lstrip('/')
    if name.startswith('TEST_') and config('TEST_DATABASE_NAME', default=''):
        db_name = config('TEST_DATABASE_NAME')
    options = {
        # El pooler de Neon (PgBouncer, mode transacció) no admet sentències preparades ni el paràmetre
        # d'arrencada `options` (§1.5): per això no hi ha `options` i es desactiven les preparades.
        'prepare_threshold': None,
        # Sense límit, un host inabastable (o un cold start de Neon fallit) deixaria el worker penjat (també el
        # health check): libpq no té cap timeout de connexió per defecte.
        'connect_timeout': 10,
    }
    query = parse_qs(parsed.query)
    sslmode = (query.get('sslmode') or [None])[0]
    if not sslmode and host not in _LOCAL_DB_HOSTS and not host.endswith('.localhost'):
        sslmode = 'require'
    if sslmode:
        options['sslmode'] = sslmode
    for name in ('sslrootcert', 'channel_binding'):
        if name in query:
            options[name] = query[name][0]
    return {
        'ENGINE': 'django.contrib.gis.db.backends.postgis',
        'NAME': db_name,
        'USER': unquote(parsed.username or ''),
        'PASSWORD': unquote(parsed.password or ''),
        'HOST': host,
        'PORT': parsed.port or 5432,
        'OPTIONS': options,
        'ATOMIC_REQUESTS': atomic_requests,
        # Amb el pooler no es poden usar cursors de servidor.
        'DISABLE_SERVER_SIDE_CURSORS': pooled,
        'CONN_MAX_AGE': 60 if pooled else 0,
        'CONN_HEALTH_CHECKS': pooled,
    }


DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

USE_TEST_DATABASES = bool(os.environ.get('PYTEST_VERSION')) or config('USE_TEST_DATABASE', default=False, cast=bool)
_test_url = (lambda var: (var,) if USE_TEST_DATABASES else ())

_app_db = _postgres_database(_test_url('TEST_DATABASE_URL_APP') + ('DATABASE_URL_APP',), pooled=True,
                             atomic_requests=True)
if _app_db:
    DATABASES['default'] = _app_db
_migrator_db = _postgres_database(_test_url('TEST_DATABASE_URL_MIGRATOR') + ('DATABASE_URL_MIGRATOR',), pooled=False,
                                  atomic_requests=False)
if _migrator_db:
    DATABASES['migrator'] = _migrator_db


AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


LANGUAGE_CODE = 'en-us'

# Zona de negoci (decisió del PO, 26/10): «avui», `timezone.localdate()`, `__date`/`Trunc*` i els `datetime` naïfs són
# hora de Madrid. Els instants es continuen desant com a `timestamptz` (UTC) i la sessió de Postgres de Django és UTC
# (Django la hi força amb USE_TZ): cap SQL pot usar `CURRENT_DATE`/`now()::date` (test de guarda a `apps/core/tests`).
TIME_ZONE = 'Europe/Madrid'

USE_I18N = True

USE_TZ = True


STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'apps.auth.authentication.FirebaseAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
}

CORS_ALLOW_ALL_ORIGINS = config('CORS_ALLOW_ALL_ORIGINS', default=True, cast=bool)
CORS_ALLOWED_ORIGINS = config('CORS_ALLOWED_ORIGINS', default='').split(',') if config('CORS_ALLOWED_ORIGINS', default='') else []
# Sense això el navegador bloquejaria els POST de la versió web, que porten la capçalera d'`apps.idempotency`.
CORS_ALLOW_HEADERS = (*default_headers, 'idempotency-key', 'x-firebase-appcheck')

PROTECTED_ACCOUNT_UIDS = frozenset({'6QR3di2ZriYtmAabGqcYotJXts22'})

FIREBASE_SERVICE_ACCOUNT_KEY = config('FIREBASE_SERVICE_ACCOUNT_KEY', default=None)

SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=False, cast=bool)
SESSION_COOKIE_SECURE = config('SESSION_COOKIE_SECURE', default=False, cast=bool)
CSRF_COOKIE_SECURE = config('CSRF_COOKIE_SECURE', default=False, cast=bool)

# Darrere d'un proxy que acaba el TLS (Cloudflare Tunnel, Cloud Run) Django rep HTTP: amb TRUST_PROXY_SSL_HEADER
# es fia de `X-Forwarded-Proto` per saber que la petició original era HTTPS (si no, SECURE_SSL_REDIRECT fa un bucle).
# Només si l'origen és inabastable sense passar pel proxy: qualsevol client directe podria falsejar la capçalera.
if config('TRUST_PROXY_SSL_HEADER', default=False, cast=bool):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

CSRF_TRUSTED_ORIGINS = [o.strip() for o in config('CSRF_TRUSTED_ORIGINS', default='').split(',') if o.strip()]

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
    }
}

RATE_LIMIT_ENABLED = config('RATE_LIMIT_ENABLED', default=True, cast=bool)
UPSTASH_REDIS_REST_URL = config('UPSTASH_REDIS_REST_URL', default='').strip()
UPSTASH_REDIS_REST_TOKEN = config('UPSTASH_REDIS_REST_TOKEN', default='').strip()
# Clau de `request.META` amb la IP real del client. Render és darrere de Cloudflare, que rebutja amb un 403 qui
# envia `CF-Connecting-IP`. En un altre allotjament cal posar-hi la seva; buida, es fa servir la IP de la connexió.
RATE_LIMIT_IP_HEADER = config('RATE_LIMIT_IP_HEADER',
                              default='HTTP_CF_CONNECTING_IP' if _env_flag('RENDER') else '')

APP_CHECK_MODE = config('APP_CHECK_MODE', default='off').strip().lower()
if APP_CHECK_MODE not in ('off', 'observe', 'enforce'):
    raise ImproperlyConfigured("APP_CHECK_MODE ha de ser off, observe o enforce")

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'standard': {
            'format': '%(asctime)s [%(levelname)s] %(name)s: %(message)s'
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'standard',
        },
    },
    'loggers': {
        'apps': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': True,
        },
    }
}

SWAGGER_SETTINGS = {
    'SECURITY_DEFINITIONS': {
        'Bearer': {
            'type': 'apiKey',
            'name': 'Authorization',
            'in': 'header',
            'description': 'Token JWT de Firebase. Format: Bearer <token>'
        }
    },
    'USE_SESSION_AUTH': False,
    'JSON_EDITOR': True,
    'SUPPORTED_SUBMIT_METHODS': ['get', 'post', 'put', 'delete', 'patch'],
}
