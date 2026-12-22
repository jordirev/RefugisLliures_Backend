"""Seed d'`uploads`: un intent pendent i un de caducat (el que esborra `purge_upload_intents`)."""
from datetime import timedelta

from django.db.models.functions import Now

from apps.core.seeding import OF_SEED_REFUGE, seed_id, seed_uid
from apps.uploads.models import UploadIntent

REQUIRES = ('core',)

CLEANUP = [
    ('moderation.upload_intents', f'starts_with(user_uid, %(uid)s) OR {OF_SEED_REFUGE}'),
]


def load(s):
    for name, age in (('intent-pendent', timedelta(0)), ('intent-caducat', timedelta(days=3))):
        s.create(UploadIntent, id=seed_id(name), user_id=seed_uid('anna'), target='refuge', refuge_id=seed_id('llac'),
                 content_type='image/jpeg', size=4096, quarantine_key=f'quarantine/{seed_id(name)}',
                 rights_confirmed_at=Now(), created_at=Now() - age, expire_at=Now() - age + timedelta(days=1))
