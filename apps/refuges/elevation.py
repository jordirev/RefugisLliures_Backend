"""
Altitud d'unes coordenades per a l'alta/edició de refugis.

La crida la fa el servidor (RGPD): el client mai contacta amb tercers i no hi exposa la seva IP. Només s'envien al
proveïdor les coordenades (cap identificador de l'usuari). El principal és Open-Elevation; si falla, Open-Meteo, que
és gratuït només per a ús no comercial (app sense anuncis ni subscripcions) i s'ha de citar junt amb Copernicus.
"""
import json
import logging
import threading
import urllib.request
from concurrent.futures import Future
from typing import Optional

logger = logging.getLogger(__name__)

OPEN_ELEVATION_URL = 'https://api.open-elevation.com/api/v1/lookup'
OPEN_METEO_URL = 'https://api.open-meteo.com/v1/elevation'
DEADLINE_SECONDS = 2.5             # per proveïdor (5 s en total); la petició ocupa un worker mentre espera
MAX_RESPONSE_BYTES = 64 * 1024     # la resposta normal són ~100 bytes


class ElevationUnavailable(Exception):
    """Cap proveïdor respon, o retornen una resposta que no es pot interpretar."""


def _fetch(request, opener) -> bytes:
    """
    Cos de la resposta, o `TimeoutError` passats `DEADLINE_SECONDS`. El timeout d'`urlopen` torna a començar a cada
    tros rebut i no compta el DNS: un proveïdor que respon a poc a poc ocuparia el worker sense límit.
    """
    result = Future()

    def run():
        try:
            with opener(request, timeout=DEADLINE_SECONDS) as response:
                result.set_result(response.read(MAX_RESPONSE_BYTES))
        except BaseException as exc:
            result.set_exception(exc)

    threading.Thread(target=run, daemon=True).start()       # un `ThreadPoolExecutor` l'esperaria en tancar el procés
    return result.result(timeout=DEADLINE_SECONDS)


def _fetch_json(url: str, opener) -> dict:
    request = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'RefugisLliures/1.0'})
    return json.loads(_fetch(request, opener).decode('utf-8'))


def _open_elevation(lat: float, lng: float, opener) -> Optional[float]:
    results = _fetch_json(f'{OPEN_ELEVATION_URL}?locations={lat:.6f},{lng:.6f}', opener).get('results') or []
    return results[0]['elevation'] if results else None


def _open_meteo(lat: float, lng: float, opener) -> float:
    return _fetch_json(f'{OPEN_METEO_URL}?latitude={lat:.6f}&longitude={lng:.6f}', opener)['elevation'][0]


PROVIDERS = (('Open-Elevation', _open_elevation), ('Open-Meteo', _open_meteo))      # per ordre de preferència


def get_elevation(lat: float, lng: float, *, opener=urllib.request.urlopen) -> Optional[int]:
    """Altitud en metres (arrodonida) o `None` si el proveïdor no en té; `ElevationUnavailable` si fallen tots."""
    error = None
    for name, provider in PROVIDERS:
        try:
            value = provider(lat, lng, opener)
            return None if value is None else round(float(value))
        except Exception as exc:
            logger.warning('%s no disponible: %s', name, type(exc).__name__)
            error = exc
    raise ElevationUnavailable("Cap proveïdor d'altitud disponible") from error
