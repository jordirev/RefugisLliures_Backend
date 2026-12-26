# Gunicorn configuration file
# gunicorn.conf.py

import os
import re

from gunicorn.glogging import Logger

# Server socket
bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
backlog = 2048

# Worker processes
# Mantén workers=1 para evitar problemas de concurrencia en entornos de desarrollo o con SQLite.
workers = 1  # No aumentes este valor si usas SQLite o para desarrollo local.
# worker_class puede ser "sync" (por defecto), "gevent", "eventlet", etc.
# Usa "sync" salvo que tengas necesidades específicas de concurrencia asíncrona.
worker_class = "sync"
# worker_connections solo aplica a worker_class asíncronos, pero puedes dejarlo por defecto.
worker_connections = 1000
# timeout define cuántos segundos esperar antes de reiniciar un worker que no responde.
timeout = 30  # Puedes aumentarlo si tienes peticiones largas.
# keepalive controla cuánto tiempo mantener conexiones HTTP abiertas.
keepalive = 2  # Puedes aumentarlo si esperas muchas conexiones persistentes.

# Reciclar el worker allibera memòria, però amb un de sol pot tallar una petició (502) i posa a zero el que es compta en
# memòria (límits per IP, flux 14): que passi poques vegades.
max_requests = 10000
max_requests_jitter = 1000

# Logging
loglevel = "info"
accesslog = "-"  # Log to stdout
errorlog = "-"   # Log to stderr
# Sense dades personals: ni IP, ni query (coordenades, cerques), ni referer, ni UID (els porta el camí)
access_log_format = '%(t)s %(m)s %(U)s %(s)s %(b)s %(M)sms'


def mask_path(path):
    """El camí amb `*` a cada tros que no és una paraula fixa de les rutes (ids, UID, claus de mitjans)."""
    masked, previous = [], ''
    for segment in path.split('/'):
        fixed = re.fullmatch(r'[a-z_-]*(\.json|\.yaml)?', segment) and previous not in ('users', 'participants')
        masked.append(segment if fixed or not segment else '*')
        previous = segment
    return '/'.join(masked)


class PrivateLogger(Logger):
    def atoms(self, *args, **kwargs):
        atoms = super().atoms(*args, **kwargs)
        # Una petició HTTP mal formada no té camí (`None`): una excepció aquí tomba el worker
        return {**atoms, 'U': mask_path(atoms['U'] or '-')}


logger_class = PrivateLogger

# Process naming
proc_name = "refugis_lliures"

# Server mechanics
preload_app = True
daemon = False
pidfile = None
user = None
group = None
tmp_upload_dir = None

# SSL (if needed in the future)
# keyfile = None
# certfile = None