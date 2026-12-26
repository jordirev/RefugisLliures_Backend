"""Tria de l'idioma de la descripció (`apps/refuges/translations.py`)."""
from types import SimpleNamespace

import pytest

from apps.refuges.translations import LANGUAGES, description_in, pending_languages, request_language, translation_hashes


@pytest.mark.parametrize('header, expected', [
    (None, 'fr'), ('', 'fr'), ('ca', 'ca'), ('es-ES,es;q=0.9', 'es'), ('EN-gb', 'en'), ('fr;q=0.2,ca;q=0.8', 'ca'),
    ('de,en;q=0.5', 'en'), ('de', 'fr'), ('*', 'fr'), ('ca;q=0,es', 'es'), ('xx;;', 'fr'), ('eu-ES,es;q=0.9', 'eu'), ('oc-ES,ca;q=0.9', 'oc'),
    ('gl-ES', 'gl'), ('pt-PT,pt;q=0.9', 'pt'), ('ca' * 5000, 'fr'),
])
def test_idioma_de_la_peticio(header, expected):
    headers = {} if header is None else {'Accept-Language': header}
    assert request_language(SimpleNamespace(headers=headers)) == expected


def test_sense_traduccio_es_dona_el_text_base():
    refuge = SimpleNamespace(description='Cabane', description_translations={'ca': 'Cabana', 'es': ''},
                             description_translation_hashes=translation_hashes('Cabane', ('fr', 'ca', 'es')))
    texts = {lang: description_in(refuge, lang) for lang in ('fr', 'ca', 'es', 'en')}
    assert texts == {'fr': 'Cabane', 'ca': 'Cabana', 'es': 'Cabane', 'en': 'Cabane'}


def test_una_traduccio_nomes_val_per_al_text_que_tradueix():
    refuge = SimpleNamespace(description='Cabane', description_translations={'ca': 'Cabana'},
                             description_translation_hashes=translation_hashes('Cabane', ('fr', 'ca')))
    others = [lang for lang in LANGUAGES if lang not in ('fr', 'ca')]
    assert pending_languages(refuge) == others
    refuge.description = 'Refugi nou'                                   # editat des de l'app, en un altre idioma
    assert description_in(refuge, 'ca') == 'Refugi nou' and pending_languages(refuge) == list(LANGUAGES)
    refuge.description = 'Cabane'                                       # es recupera el text: la traducció torna a valer
    assert description_in(refuge, 'ca') == 'Cabana' and pending_languages(refuge) == others


@pytest.mark.parametrize('text', ['', ' \n'])
def test_sense_descripcio_no_hi_ha_res_a_traduir(text):
    assert pending_languages(SimpleNamespace(description=text, description_translation_hashes={})) == []
