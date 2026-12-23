"""Middleware comú a tota l'API."""
from django.http import JsonResponse

MAX_BODY_BYTES = 1024 * 1024        # cap petició JSON vàlida arriba a 300 KB; els fitxers van directes a R2


class RequestBodyLimitMiddleware:
    """
    Respon 413 a una petició amb un cos de més d'1 MB, o de mida no declarada (`Transfer-Encoding: chunked`), sense
    llegir-lo. DRF llegeix el cos directament de la petició i se salta `DATA_UPLOAD_MAX_MEMORY_SIZE` de Django.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self._too_large(request.environ):
            return JsonResponse({
                'error': 'Petició massa gran',
                'message': "El cos no pot passar d'1 MB i la petició n'ha de dir la mida (Content-Length)",
            }, status=413)
        return self.get_response(request)

    @staticmethod
    def _too_large(environ):
        if 'HTTP_TRANSFER_ENCODING' in environ:
            # Django donaria aquest cos per buit. No es mira si n'hi ha: llegir-lo faria esperar el worker, sense token
            return environ['REQUEST_METHOD'] in ('POST', 'PUT', 'PATCH')
        try:
            return int(environ.get('CONTENT_LENGTH') or 0) > MAX_BODY_BYTES
        except ValueError:
            return False            # Django la llegeix com a 0: no arriba cap cos a la vista
