import subprocess
import sys
from unittest.mock import patch

import imagehash
import numpy as np
import pytest
from django.conf import settings
from PIL import Image

from apps.uploads.media import image_processing_service as ips

pytestmark = pytest.mark.unit


def images():
    rng = np.random.default_rng(1)
    gradient = np.tile(np.arange(256), (200, 1))
    quarter = rng.integers(0, 256, (16, 16))
    half = np.hstack([quarter, quarter[:, ::-1]])
    pixels = [rng.integers(0, 256, (90, 130)), np.full((40, 50), 77), gradient, gradient.T,
              np.vstack([half, half[::-1]]), *(np.kron(rng.integers(0, 256, (4, 4)), np.ones((8, 8))) for _ in range(50))]
    return [Image.fromarray(values.astype('uint8')) for values in pixels] + [Image.new('RGBA', (30, 60), (9, 80, 7, 90))]


def test_el_phash_es_identic_al_d_imagehash():
    assert ips._scipy_dct() is not None
    assert [ips.compute_phash(img) for img in images()] == [str(imagehash.phash(img.convert('RGB'))) for img in images()]


def test_si_scipy_canvia_de_lloc_el_phash_surt_igual():
    img = images()[0]
    expected = ips.compute_phash(img)
    ips._scipy_dct.cache_clear()
    try:
        with patch.object(ips.glob, 'glob', return_value=[]):
            assert ips.compute_phash(img) == expected and ips._scipy_dct() is None
    finally:
        ips._scipy_dct.cache_clear()


def test_processar_una_foto_no_carrega_scipy():
    code = ("import io, sys; from django.conf import settings; settings.configure(TIME_ZONE='Europe/Madrid', USE_TZ=True); "
            "from PIL import Image; from apps.uploads.media.image_processing_service import process_image; "
            "data = io.BytesIO(); Image.new('RGB', (60, 40)).save(data, 'WEBP'); process_image(data.getvalue()); "
            "print('scipy' in sys.modules)")
    output = subprocess.run([sys.executable, '-c', code], cwd=settings.BASE_DIR, capture_output=True, text=True, check=True)
    assert output.stdout.strip() == 'False'
