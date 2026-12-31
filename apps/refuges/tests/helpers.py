import importlib
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext

ROOT = Path(__file__).resolve().parents[3]
JSON_PATH = ROOT / 'apps' / 'refuges' / 'data' / 'final_data_refuges.json'
VERIFY = 'apps.auth.middleware.auth.verify_id_token'

AMENITY_FIELDS = ('manque_un_mur', 'cheminee', 'poele', 'couvertures', 'latrines', 'bois', 'eau', 'matelas',
                  'couchage', 'bas_flancs', 'lits', 'mezzanine_etage')
REFUGE_TYPES = ('non gardé', 'fermée', 'cabane ouverte mais ocupee par le berger l ete', 'orri', 'emergence',
                'key_needed')
BASE_KEYS = {'id', 'name', 'coord', 'altitude', 'places', 'info_comp', 'description', 'links', 'type',
             'modified_at', 'region', 'departement', 'condition'}
MEDIA_ITEM_KEYS = {'key', 'url', 'thumb_url', 'media_type', 'width', 'height', 'blurhash', 'creator_uid',
                   'uploaded_at', 'taken_at', 'experience_id', 'renovation_id', 'external_source_url'}

T0 = datetime(2025, 1, 1, 10, 0, tzinfo=dt_timezone.utc)


def refuge_models():
    return importlib.import_module('apps.refuges.models')


def account_models():
    return importlib.import_module('apps.accounts.models')


def load_json():
    return json.loads(JSON_PATH.read_text(encoding='utf-8'))


def make_user(uid='u1', username='', **fields):
    from apps.core.rls import system_context
    am = account_models()
    with system_context():
        user = am.UserAccount.objects.create(uid=uid, **fields)
        am.UserPublicProfile.objects.create(user_id=uid, username=username)
    return user


@contextmanager
def as_owner():
    with connection.cursor() as cursor:
        cursor.execute('SET ROLE test_fixtures')
    yield
    # Només si no hi ha hagut excepció: si n'hi ha, la transacció (o el punt de desat) està avortada i el seu
    # `ROLLBACK` ja desfà el `SET ROLE`; executar res aquí faria fallar el `ROLLBACK TO SAVEPOINT` de Django.
    with connection.cursor() as cursor:
        cursor.execute('RESET ROLE')


def make_refuge(name='Refugi Test', lat=42.5, long=1.5, amenities=None, links=None, **fields):
    from django.contrib.gis.geos import Point
    rm = refuge_models()
    fields.setdefault('type_id', fields.pop('type', 'non gardé'))
    with as_owner():
        refuge = rm.Refuge.objects.create(name=name, coord=Point(long, lat, srid=4326), **fields)
        rm.RefugeAmenities.objects.create(refuge=refuge, **(amenities or {}))
        for position, url in enumerate(links or []):
            rm.RefugeLink.objects.create(refuge=refuge, position=position, url=url)
    return refuge


def make_media(refuge, creator_uid, key=None, status='visible', minutes=0, **fields):
    from apps.core.rls import system_context
    rm = refuge_models()
    key = key or f'refugis-lliures/{refuge.pk}/{creator_uid}-{minutes}-{status}.webp'
    fields.setdefault('media_type', 'image')
    fields.setdefault('content_type', 'image/webp')
    fields.setdefault('rights_confirmed_at', T0)
    with system_context():
        return rm.RefugeMedia.objects.create(
            key=key, refuge=refuge, creator_id=creator_uid, status=status,
            uploaded_at=T0 + timedelta(minutes=minutes), **fields)


ENSURE_TAG = '/*ensure_profile*/'


def ensure_profile(uid):
    from apps.core.rls import system_context
    with system_context():
        with connection.cursor() as cur:
            cur.execute(f'{ENSURE_TAG} INSERT INTO users.users (uid) VALUES (%s) ON CONFLICT (uid) DO NOTHING', [uid])
            cur.execute(f'{ENSURE_TAG} INSERT INTO users.user_public_profiles (uid) VALUES (%s) '
                        'ON CONFLICT (uid) DO NOTHING', [uid])


def api_get(client, path, claims=None, *, ensure=True, **extra):
    if claims is None:
        return client.get(path, **extra)
    if ensure:
        ensure_profile(claims['uid'])
    with patch(VERIFY, return_value=claims):
        return client.get(path, HTTP_AUTHORIZATION='Bearer tok', **extra)


def api_delete(client, path, claims=None, *, ensure=True, **extra):
    if claims is None:
        return client.delete(path, **extra)
    if ensure:
        ensure_profile(claims['uid'])
    with patch(VERIFY, return_value=claims):
        return client.delete(path, HTTP_AUTHORIZATION='Bearer tok', **extra)


def user_claims(uid='u1'):
    return {'uid': uid, 'role': 'user'}


def admin_claims(uid='adm'):
    return {'uid': uid, 'role': 'admin'}


_NOISE = ('set_config', "current_setting('app.", 'SAVEPOINT', 'RELEASE SAVEPOINT', 'ROLLBACK TO SAVEPOINT', ENSURE_TAG)


class QueryCounter:
    def __enter__(self):
        self._ctx = CaptureQueriesContext(connection)
        self._ctx.__enter__()
        return self

    def __exit__(self, *exc):
        self._ctx.__exit__(*exc)
        self.queries = [q['sql'] for q in self._ctx.captured_queries
                        if not any(n in q['sql'] for n in _NOISE)]
        self.count = len(self.queries)
        return False
