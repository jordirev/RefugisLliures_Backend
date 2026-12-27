import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'refugis_lliures.settings')

application = get_asgi_application()
