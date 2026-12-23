"""El límit del cos s'aplica per HTTP real, sense token i sense esperar que arribi el cos."""
import http.client
from urllib.parse import urlsplit


def test_respon_413_sense_esperar_el_cos(anonymous):
    connection = http.client.HTTPConnection(urlsplit(anonymous.base_url).netloc, timeout=20)
    connection.putrequest('POST', '/api/refuges-proposals/')
    connection.putheader('Content-Type', 'application/json')
    connection.putheader('Content-Length', str(50 * 1024 * 1024))
    connection.endheaders()                         # no s'envia mai el cos
    assert connection.getresponse().status == 413
    connection.close()
