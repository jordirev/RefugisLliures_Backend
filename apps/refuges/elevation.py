"""
Altitud d'unes coordenades per a l'alta/edició de refugis.

La crida a Open-Elevation la fa el servidor (RGPD): el client mai contacta amb tercers i no hi exposa la seva IP.
Només s'envien al proveïdor les coordenades (cap identificador de l'usuari).
"""
import json
import logging
import threading
import urllib.request
from concurrent.futures import Future
from typing import Optional

logger = logging.getLogger(__name__)

OPEN_ELEVATION_URL = 'https://api.open-elevation.com/api/v1/lookup'
TIMEOUT_SECONDS = 3                # per operació de xarxa
DEADLINE_SECONDS = 5               # per a tota la crida; la petició ocupa un worker mentre espera
MAX_RESPONSE_BYTES = 64 * 1024     # la resposta normal són ~100 bytes


class ElevationUnavailable(Exception):
    """El proveïdor no respon o retorna una resposta que no es pot interpretar."""


def _fetch(request, opener) -> bytes:
    """
    Cos de la resposta, o `TimeoutError` passats `DEADLINE_SECONDS`. El timeout d'`urlopen` torna a començar a cada
    tros rebut i no compta el DNS: un proveïdor que respon a poc a poc ocuparia el worker sense límit.
    """
    result = Future()

    def run():
        try:
            with opener(request, timeout=TIMEOUT_SECONDS) as response:
                result.set_result(response.read(MAX_RESPONSE_BYTES))
        except BaseException as exc:
            result.set_exception(exc)

    threading.Thread(target=run, daemon=True).start()       # un `ThreadPoolExecutor` l'esperaria en tancar el procés
    return result.result(timeout=DEADLINE_SECONDS)


def get_elevation(lat: float, lng: float, *, opener=urllib.request.urlopen) -> Optional[int]:
    """Altitud en metres (arrodonida) o `None` si el proveïdor no en té; `ElevationUnavailable` si falla."""
    url = f'{OPEN_ELEVATION_URL}?locations={lat:.6f},{lng:.6f}'
    request = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'RefugisLliures/1.0'})
    try:
        data = json.loads(_fetch(request, opener).decode('utf-8'))
        results = data.get('results') or []
        if not results:
            return None
        return round(float(results[0]['elevation']))
    except Exception as exc:
        raise ElevationUnavailable('Open-Elevation no disponible') from exc
