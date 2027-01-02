from functools import lru_cache


def _deferred(factory, **options):
    """drf-yasg arrossega el validador d'esquemes: no es carrega fins que algú obre la documentació."""
    @lru_cache(maxsize=None)
    def schema_view():
        from .schema import SchemaView
        return getattr(SchemaView, factory)(**options)

    def view(request, **kwargs):
        return schema_view()(request, **kwargs)
    return view


class SchemaView:
    @staticmethod
    def without_ui(**options):
        return _deferred('without_ui', **options)

    @staticmethod
    def with_ui(renderer, **options):
        return _deferred('with_ui', renderer=renderer, **options)
