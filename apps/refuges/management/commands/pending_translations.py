"""
Llista en JSON les descripcions que falta traduir (`apps/refuges/translations.py`): una per refugi, amb l'original, els
idiomes pendents, el hash que han de portar les traduccions noves i les antigues, per si només ha canviat una frase.
"""
import json

from django.core.management.base import BaseCommand

from apps.refuges.models import Refuge
from apps.refuges.translations import pending_languages, text_hash


class Command(BaseCommand):
    help = 'Descripcions de refugis pendents de traduir, en JSON'

    def handle(self, *args, **options):
        pending = []
        for refuge in Refuge.objects.order_by('name', 'id'):
            languages = pending_languages(refuge)
            if languages:
                pending.append({'id': str(refuge.pk), 'name': refuge.name, 'languages': languages,
                                'hash': text_hash(refuge.description), 'description': refuge.description,
                                'old_translations': refuge.description_translations})
        self.stdout.write(json.dumps(pending, ensure_ascii=False, indent=2))
