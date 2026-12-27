import hashlib

from django.utils.cache import patch_vary_headers
from django.utils.translation.trans_real import parse_accept_lang_header

BASE_LANGUAGE = 'fr'
TRANSLATED_LANGUAGES = ('ca', 'es', 'en', 'eu', 'gl', 'oc', 'pt')
LANGUAGES = (BASE_LANGUAGE, *TRANSLATED_LANGUAGES)


def request_language(request):
    for code, _ in parse_accept_lang_header(request.headers.get('Accept-Language', '')):
        language = code.split('-')[0]
        if language in LANGUAGES:
            return language
    return BASE_LANGUAGE


def text_hash(text):
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


def translation_hashes(description, languages):
    return dict.fromkeys(languages, text_hash(description)) if description else {}


def description_in(refuge, language):
    text = refuge.description_translations.get(language)
    if text and refuge.description_translation_hashes.get(language) == text_hash(refuge.description):
        return text
    return refuge.description


def pending_languages(refuge):
    if not refuge.description.strip():
        return []
    current = text_hash(refuge.description)
    return [lang for lang in LANGUAGES if refuge.description_translation_hashes.get(lang) != current]


def vary_on_language(response):
    patch_vary_headers(response, ['Accept-Language'])
    return response
