from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = 'apps.core'
    label = 'core'
    verbose_name = 'Nucli de la BD (schemas, funcions, RLS)'

    def ready(self):
        from . import rls_hook
        rls_hook.install()
