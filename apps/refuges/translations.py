"""
Idioma de la descripció d'un refugi.

`refuges.description` és el text original: el del catàleg és en francès, però qui l'edita des de l'app l'escriu en el seu
idioma. `description_translations` en desa les traduccions, `{"ca": ..., "es": ...}`, i `description_translation_hashes`
diu per a cada idioma de quin text surten, amb l'MD5 de l'original: `{"fr": "9f0c...", "ca": "9f0c..."}`. L'idioma en què
està escrit l'original també hi té el hash, però no té traducció.

Un idioma sense hash, o amb el d'un altre text, està pendent de traduir i mentrestant s'hi veu l'original. Per això ningú
no ha de buidar res en canviar `description`: les traduccions antigues deixen de servir-se soles.
"""
import hashlib

from django.utils.cache import patch_vary_headers
from django.utils.translation.trans_real import parse_accept_lang_header

BASE_LANGUAGE = 'fr'
TRANSLATED_LANGUAGES = ('ca', 'es', 'en', 'eu', 'gl', 'oc', 'pt')   # `oc`: aranès
LANGUAGES = (BASE_LANGUAGE, *TRANSLATED_LANGUAGES)


def request_language(request):
    """Primer idioma de l'app que accepta el client (`Accept-Language`); el del catàleg si no n'hi ha cap."""
    for code, _ in parse_accept_lang_header(request.headers.get('Accept-Language', '')):
        language = code.split('-')[0]
        if language in LANGUAGES:
            return language
    return BASE_LANGUAGE


def text_hash(text):
    """El mateix que `md5(text)` a PostgreSQL."""
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


def translation_hashes(description, languages):
    """Hashes d'una descripció que ja es pot llegir en aquests idiomes."""
    return dict.fromkeys(languages, text_hash(description)) if description else {}


def description_in(refuge, language):
    """Descripció del refugi en l'idioma demanat, o l'original si la traducció falta o és d'un text anterior."""
    text = refuge.description_translations.get(language)
    if text and refuge.description_translation_hashes.get(language) == text_hash(refuge.description):
        return text
    return refuge.description


def pending_languages(refuge):
    """Idiomes en què falta traduir la descripció actual."""
    if not refuge.description.strip():
        return []
    current = text_hash(refuge.description)
    return [lang for lang in LANGUAGES if refuge.description_translation_hashes.get(lang) != current]


def vary_on_language(response):
    """La mateixa URL respon textos diferents segons l'idioma: cap memòria cau els pot barrejar."""
    patch_vary_headers(response, ['Accept-Language'])
    return response
