import base64
import json
import secrets
import time
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PROJECT = 'demo-refugis-lliures'      # el prefix `demo-` fa que l'emulador no pugui tocar cap projecte real
RENEW_BEFORE = 300                    # segons abans de caducar en què es demana un token nou
_LOOPBACK = {'127.0.0.1', 'localhost', '::1'}


def expires_at(token):
    payload = token.split('.')[1]
    return json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))['exp']


class TokenProvider:
    def __init__(self, emulator_host):
        if urlsplit(f'//{emulator_host}').hostname not in _LOOPBACK:
            raise ValueError("Els tokens de prova només es demanen a un emulador d'aquesta màquina")
        self._base = f'http://{emulator_host}/identitytoolkit.googleapis.com/v1'
        self._http = requests.Session()
        # L'emulador tanca les connexions inactives: es torna a provar (totes les crides es poden repetir).
        self._http.mount('http://', HTTPAdapter(max_retries=Retry(total=2, allowed_methods=None)))
        self._passwords = {}
        self._tokens = {}

    def _call(self, path, body, owner=False):
        response = self._http.post(
            f'{self._base}/{path}', json=body, params=None if owner else {'key': 'emulator'},
            headers={'Authorization': 'Bearer owner'} if owner else {}, timeout=30)
        response.raise_for_status()
        return response.json()

    def register(self, uid, admin=False):
        password = secrets.token_urlsafe(24)
        account = {'localId': uid, 'email': f'{uid}@e2e.invalid', 'password': password}
        try:
            self._call(f'projects/{PROJECT}/accounts', account, owner=True)
        except requests.HTTPError:
            self._call(f'projects/{PROJECT}/accounts:update', account, owner=True)
        self._call(f'projects/{PROJECT}/accounts:update',
                   {'localId': uid, 'customAttributes': json.dumps({'role': 'admin'} if admin else {})}, owner=True)
        self._passwords[uid] = password
        self._tokens.pop(uid, None)

    def disable(self, uid):
        self._call(f'projects/{PROJECT}/accounts:update', {'localId': uid, 'disableUser': True}, owner=True)

    def exists(self, uid):
        return bool(self._call(f'projects/{PROJECT}/accounts:lookup', {'localId': [uid]}, owner=True).get('users'))

    def token(self, uid):
        token = self._tokens.get(uid)
        if token is None or expires_at(token) - time.time() < RENEW_BEFORE:
            token = self._call('accounts:signInWithPassword', {
                'email': f'{uid}@e2e.invalid', 'password': self._passwords[uid], 'returnSecureToken': True})['idToken']
            self._tokens[uid] = token
        return token
