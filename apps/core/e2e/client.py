"""Client HTTP dels e2e: una instància per usuari, amb el token al dia a cada petició."""
import requests

TIMEOUT = 90


class ApiClient:
    """`client.get('/refuges/')` -> `requests.Response`. Sense `uid` és un client anònim."""

    def __init__(self, base_url, uid=None, tokens=None):
        self.base_url = base_url.rstrip('/')
        self.uid = uid
        self._tokens = tokens
        self._http = requests.Session()

    def request(self, method, path, **kwargs):
        headers = dict(kwargs.pop('headers', None) or {})
        if self.uid and 'Authorization' not in headers:
            headers['Authorization'] = f'Bearer {self._tokens.token(self.uid)}'
        return self._http.request(method, f'{self.base_url}/api{path}', headers=headers, timeout=TIMEOUT, **kwargs)

    def get(self, path, **kwargs):
        return self.request('GET', path, **kwargs)

    def post(self, path, json=None, **kwargs):
        return self.request('POST', path, json=json, **kwargs)

    def patch(self, path, json=None, **kwargs):
        return self.request('PATCH', path, json=json, **kwargs)

    def delete(self, path, **kwargs):
        return self.request('DELETE', path, **kwargs)
