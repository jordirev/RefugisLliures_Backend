import gc
import os
import re

from gunicorn.glogging import Logger

gc.disable()

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
backlog = 2048

workers = 1
worker_class = "sync"
worker_connections = 1000
timeout = 30
keepalive = 2

max_requests = 10000
max_requests_jitter = 1000

loglevel = "info"
accesslog = "-"
errorlog = "-"
access_log_format = '%(t)s %(m)s %(U)s %(s)s %(b)s %(M)sms'


def mask_path(path):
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

proc_name = "refugis_lliures"

preload_app = True


def when_ready(server):
    from django.urls import get_resolver
    get_resolver().url_patterns
    gc.freeze()
    gc.enable()


daemon = False
pidfile = None
user = None
group = None
tmp_upload_dir = None
