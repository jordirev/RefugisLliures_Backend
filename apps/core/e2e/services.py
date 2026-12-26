"""Serveis que necessiten els e2e, tots a 127.0.0.1. S'atura només el que s'ha engegat aquí."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import boto3
import requests
from django.conf import settings

from .tokens import PROJECT

AUTH_PORT, STORAGE_PORT, SERVER_PORT = 9099, 9010, 8020
BUCKET = 'refugis-e2e'
# El servidor i les comandes (`manage`) fan servir l'R2 simulat, mai el de debò
STORAGE_ENV = {'R2_ACCESS_KEY_ID': 'e2e', 'R2_SECRET_ACCESS_KEY': 'e2e',
               'R2_ENDPOINT': f'http://127.0.0.1:{STORAGE_PORT}', 'R2_BUCKET_NAME': BUCKET}


class ServiceError(Exception):
    """Un servei no s'ha pogut engegar."""


def _listening(port):
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def _wait(url, seconds, what, process=None):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            break
        try:
            if requests.get(url, timeout=10).status_code < 500:
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    raise ServiceError(f'{what} no ha respost a {url}')


def _executable(name):
    path = shutil.which(name)
    if path is None:
        raise ServiceError(f'Cal tenir `{name}` instal·lat (docs/guides/e2e.md)')
    return path


def _stop_tree(process):
    """Atura el procés i els seus fills (`npx` i el `runserver` del launcher de Windows en tenen)."""
    if process.poll() is None:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], capture_output=True, check=False)
        else:
            process.terminate()
        process.wait(timeout=30)


class Stack:
    """`with Stack(log_dir) as stack:` engega emulador, magatzem i servidor; en sortir ho atura tot."""

    def __init__(self, log_dir):
        self.log_dir = Path(log_dir)
        self.auth_host = f'127.0.0.1:{AUTH_PORT}'
        self.base_url = f'http://127.0.0.1:{SERVER_PORT}'
        self._undo = []

    def __enter__(self):
        try:
            self._start_auth()
            self._start_storage()
            self._start_server()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc):
        while self._undo:
            self._undo.pop()()

    def _spawn(self, name, args, **kwargs):
        log = open(self.log_dir / f'{name}.log', 'w', encoding='utf-8')
        self._undo.append(log.close)
        process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kwargs)
        self._undo.append(lambda: _stop_tree(process))
        return process

    def _start_auth(self):
        if _listening(AUTH_PORT):       # ja n'hi ha un d'engegat (arrencar-lo és el més lent): es reaprofita
            return
        folder = tempfile.mkdtemp(prefix='refugis-e2e-')
        self._undo.append(lambda: shutil.rmtree(folder, ignore_errors=True))
        Path(folder, 'firebase.json').write_text(json.dumps(
            {'emulators': {'auth': {'port': AUTH_PORT, 'host': '127.0.0.1'}, 'ui': {'enabled': False}}}))
        installed = shutil.which('firebase')
        firebase = [installed] if installed else [_executable('npx'), '-y', 'firebase-tools']
        process = self._spawn('emulador', [*firebase, 'emulators:start', '--only', 'auth', '--project', PROJECT],
                              cwd=folder)
        _wait(f'http://{self.auth_host}/', 300, 'El Firebase Auth Emulator', process)

    def _start_storage(self):
        """S3 simulat (`moto`) en lloc de R2: buit a cada execució i sense credencials de debò."""
        endpoint = STORAGE_ENV['R2_ENDPOINT']
        process = self._spawn('r2', [sys.executable, '-m', 'moto.server', '-H', '127.0.0.1', '-p', str(STORAGE_PORT)])
        _wait(f'{endpoint}/moto-api/', 60, "L'R2 simulat", process)
        boto3.client('s3', endpoint_url=endpoint, aws_access_key_id='e2e', aws_secret_access_key='e2e',
                     region_name='us-east-1').create_bucket(Bucket=BUCKET)

    def _start_server(self):
        if _listening(SERVER_PORT):
            raise ServiceError(f'El port {SERVER_PORT} està ocupat')
        # L'emulador accepta tokens sense signar: el servidor només escolta a 127.0.0.1.
        env = {**os.environ, **STORAGE_ENV, 'RATE_LIMIT_ENABLED': 'false',     # els e2e creen molts usuaris seguits
               'APP_CHECK_MODE': 'off',
               'FIREBASE_AUTH_EMULATOR_HOST': self.auth_host, 'GCLOUD_PROJECT': PROJECT,
               'PYTHONUTF8': '1', 'PYTHONUNBUFFERED': '1'}
        env.pop('TESTING', None)
        process = self._spawn('servidor', [
            sys.executable, 'manage.py', 'runserver', f'127.0.0.1:{SERVER_PORT}', '--noreload'],
            cwd=settings.BASE_DIR, env=env)
        _wait(f'{self.base_url}/api/health/', 180, 'El servidor', process)
