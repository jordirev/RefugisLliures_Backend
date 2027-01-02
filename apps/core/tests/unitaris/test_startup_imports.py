import os
import subprocess
import sys

import pytest
from django.conf import settings

pytestmark = pytest.mark.unit
NOT_NEEDED_TO_SERVE = {'PIL.Image', 'pillow_heif', 'scipy', 'imagehash', 'swagger_spec_validator', 'googleapiclient'}


def test_en_arrencar_no_es_carrega_el_que_no_cal_per_atendre():
    code = ("import sys, django; django.setup(); from django.urls import get_resolver; get_resolver().url_patterns; "
            "print(*sys.modules)")
    env = {**os.environ, 'DJANGO_SETTINGS_MODULE': 'refugis_lliures.settings', 'TESTING': 'true'}
    loaded = subprocess.run([sys.executable, '-c', code], cwd=settings.BASE_DIR, env=env, capture_output=True,
                            text=True, check=True).stdout.split()
    assert 'apps.uploads.views' in loaded and not NOT_NEEDED_TO_SERVE & set(loaded)
