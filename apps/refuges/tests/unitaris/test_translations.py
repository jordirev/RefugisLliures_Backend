"""Tria de l'idioma de la descripció (`apps/refuges/translations.py`)."""
from types import SimpleNamespace

import pytest

from apps.refuges.translations import description_in, request_language


@pytest.mark.parametrize('header, expected', [
    (None, 'fr'), ('', 'fr'), ('ca', 'ca'), ('es-ES,es;q=0.9', 'es'), ('EN-gb', 'en'), ('fr;q=0.2,ca;q=0.8', 'ca'),
    ('de,en;q=0.5', 'en'), ('de', 'fr'), ('*', 'fr'), ('ca;q=0,es', 'es'), ('xx;;', 'fr'), ('eu-ES,es;q=0.9', 'eu'), ('ca' * 5000, 'fr'),
])
def test_idioma_de_la_peticio(header, expected):
    headers = {} if header is None else {'Accept-Language': header}
    assert request_language(SimpleNamespace(headers=headers)) == expected


def test_sense_traduccio_es_dona_el_text_base():
    refuge = SimpleNamespace(description='Cabane', description_translations={'ca': 'Cabana', 'es': ''})
    texts = {lang: description_in(refuge, lang) for lang in ('fr', 'ca', 'es', 'en')}
    assert texts == {'fr': 'Cabane', 'ca': 'Cabana', 'es': 'Cabane', 'en': 'Cabane'}
