"""
Idioma de la descripció d'un refugi.

`refuges.description` és el text base (el del catàleg és en francès) i `description_translations`, un objecte
`{"ca": ..., "es": ..., "en": ..., "eu": ...}`. Si el text base canvia, les traduccions ja no hi corresponen i es buiden: fins que
no se'n posin de noves, tothom veu el text nou (`apps/proposals/services.py`).
"""
from django.utils.cache import patch_vary_headers
from django.utils.translation.trans_real import parse_accept_lang_header

BASE_LANGUAGE = 'fr'
TRANSLATED_LANGUAGES = ('ca', 'es', 'en', 'eu')
LANGUAGES = (BASE_LANGUAGE, *TRANSLATED_LANGUAGES)


def request_language(request):
    """Primer idioma de l'app que accepta el client (`Accept-Language`); el del text base si no n'hi ha cap."""
    for code, _ in parse_accept_lang_header(request.headers.get('Accept-Language', '')):
        language = code.split('-')[0]
        if language in LANGUAGES:
            return language
    return BASE_LANGUAGE


def description_in(refuge, language):
    """Descripció del refugi en l'idioma demanat, o el text base si no hi ha traducció."""
    return refuge.description_translations.get(language) or refuge.description


def vary_on_language(response):
    """La mateixa URL respon textos diferents segons l'idioma: cap memòria cau els pot barrejar."""
    patch_vary_headers(response, ['Accept-Language'])
    return response
