"""Fixtures dels e2e. Els tests només parlen HTTP: cap no importa models ni toca la BD."""
import io
import os
import secrets
import subprocess
import sys

import pytest
import requests
from PIL import Image

from apps.core.seeding.base import seed_name, seed_uid

from .client import ApiClient
from .services import STORAGE_ENV
from .tokens import TokenProvider


def pytest_collection_modifyitems(config, items):
    """Marca com a `e2e` el que hi ha a `tests/e2e/` i ho salta si no s'executa amb `manage.py e2e`."""
    ready = bool(os.environ.get('E2E_BASE_URL'))
    for item in items:
        if 'e2e' in item.path.parent.parts and 'tests' in item.path.parent.parts:
            item.add_marker('e2e')
            if not ready:
                item.add_marker(pytest.mark.skip(reason='Els e2e s\'executen amb `python manage.py e2e`'))


@pytest.fixture(scope='session')
def e2e_target():
    """`local` o `dev` (Neon)."""
    return os.environ['E2E_TARGET']


@pytest.fixture(scope='session')
def tokens():
    return TokenProvider(os.environ['E2E_AUTH_HOST'])


@pytest.fixture(scope='session')
def anonymous():
    """Client sense token."""
    return ApiClient(os.environ['E2E_BASE_URL'])


@pytest.fixture(scope='session')
def login(tokens):
    """`login('seed-anna')` -> client autenticat amb aquest UID (no crea cap perfil a l'API)."""
    def _login(uid, admin=False):
        tokens.register(uid, admin=admin)
        return ApiClient(os.environ['E2E_BASE_URL'], uid, tokens)
    return _login


@pytest.fixture(scope='session')
def seeded(login):
    """`seeded('anna')` -> client d'un usuari de les seeds (`apps/core/seeds.py`)."""
    clients = {}

    def _seeded(name):
        if name not in clients:
            clients[name] = login(seed_uid(name), admin=name == 'admin')
        return clients[name]
    return _seeded


@pytest.fixture(scope='session')
def admin(seeded):
    return seeded('admin')


@pytest.fixture(scope='session')
def make_user(login):
    """Usuari nou donat d'alta per l'API. Amb `birth_date=None` no confirma l'edat."""
    def _make_user(username='E2E', birth_date='1990-01-01'):
        client = login(seed_uid(f'e2e-{secrets.token_hex(6)}'))
        body = {'username': username, **({'birth_date': birth_date} if birth_date else {})}
        response = client.post('/users/', body)
        assert response.status_code == 201, response.text
        return client
    return _make_user


@pytest.fixture
def user(make_user):
    return make_user()


@pytest.fixture(scope='session')
def make_refuge(make_user, admin):
    """Refugi nou fet per l'API (proposta + aprovació), al mig de l'oceà i lluny dels altres. Retorna l'id."""
    author = make_user()

    def _make_refuge(**fields):
        name = fields.pop('name', None) or seed_name(f'e2e {secrets.token_hex(6)}')
        coord = {'lat': -(10 + secrets.randbelow(30_000) / 1000), 'long': -(10 + secrets.randbelow(15_000) / 1000)}
        response = author.post('/refuges-proposals/', {
            'action': 'create', 'payload': {'name': name, 'coord': coord, **fields}})
        assert response.status_code == 201, response.text
        response = admin.post(f"/refuges-proposals/{response.json()['id']}/approve/")
        assert response.status_code == 200, response.text
        results = admin.get('/refuges/', params={'name': name}).json()['results']     # la cerca és aproximada
        return next(refuge['id'] for refuge in results if refuge['name'] == name)
    return _make_refuge


@pytest.fixture
def refuge(make_refuge):
    return make_refuge()


def make_image(fmt='JPEG', size=(64, 48)):
    """Bytes d'una imatge vàlida i diferent cada vegada."""
    buffer = io.BytesIO()
    Image.frombytes('RGB', size, secrets.token_bytes(size[0] * size[1] * 3)).save(buffer, format=fmt)
    return buffer.getvalue()


@pytest.fixture(scope='session')
def upload():
    """`upload(client, 'refuge', refuge_id=id)`: intent, PUT i confirmació. Retorna la resposta de confirmar."""
    def _upload(client, target, files=None, content_type='image/jpeg', **ids):
        files = files or [make_image()]
        response = client.post('/media/upload-intents/', {
            'target': target, 'rights_confirmed': True, **ids,
            'files': [{'content_type': content_type, 'size': len(data)} for data in files]})
        assert response.status_code == 201, response.text
        intents = response.json()['uploads']
        for intent, data in zip(intents, files):
            put = requests.put(intent['put_url'], data=data, headers=intent['headers'], timeout=60)
            assert put.status_code == 200, put.text
        return client.post('/media/upload-intents/confirm/', {'upload_ids': [i['upload_id'] for i in intents]})
    return _upload


@pytest.fixture
def manage(e2e_target):
    """Executa una comanda de `manage.py`. Només en local: els processos diaris i les purgues toquen files de tothom."""
    if e2e_target != 'local':
        pytest.skip('Aquesta comanda només es prova contra un Postgres local')

    def _manage(*args):
        return subprocess.run([sys.executable, 'manage.py', *args], capture_output=True, text=True, encoding='utf-8',
                              check=False, timeout=120, env={**os.environ, **STORAGE_ENV})
    return _manage
