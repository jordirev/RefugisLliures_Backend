"""Processament de mitjans: formats i metadades reals que abans es rebutjaven, memòria i moderació fail-closed."""
import io
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image, ImageDraw

from apps.uploads.media import image_processing_service as ips
from apps.uploads.media.image_processing_service import MediaRejected, _parse_exif_date, image_processing_service
from apps.uploads.tests.media_helpers import make_jpeg_with_gps, make_mp4, make_png

pytestmark = pytest.mark.unit


def scene(size):
    """Imatge amb contingut (degradat i formes): un color pla no diria res del pHash."""
    img = Image.linear_gradient('L').resize(size).convert('RGB')
    draw = ImageDraw.Draw(img)
    width, height = size
    draw.ellipse((width // 8, height // 8, width // 2, height // 2), fill=(220, 40, 30))
    draw.rectangle((width // 2, height // 2, width * 7 // 8, height * 3 // 4), fill=(20, 90, 200))
    return img


def encoded(img, fmt, **kwargs):
    buf = io.BytesIO()
    img.save(buf, fmt, **kwargs)
    return buf.getvalue()


def decoded(data):
    return Image.open(io.BytesIO(data))


# ---------- formats ----------

def test_jpeg_amb_una_segona_imatge_incrustada_es_publica():
    """Pillow obre com a «MPO» un JPEG amb un índex MPF (previsualització o mapa de guany d'alguns mòbils)."""
    data = encoded(scene((640, 480)), 'MPO', save_all=True, append_images=[Image.new('RGB', (100, 50))])
    assert data[:3] == b'\xff\xd8\xff' and decoded(data).format == 'MPO'
    result = image_processing_service.process(data, 'image/jpeg')
    out = decoded(result.main_bytes)
    assert (result.content_type, out.format, out.size) == ('image/webp', 'WEBP', (640, 480))
    assert getattr(out, 'n_frames', 1) == 1 and dict(out.getexif()) == {} and 'mp' not in out.info


def test_heif_amb_diverses_imatges_es_redueix():
    """El fitxer torna a la mida original a cada `load()`: la reducció no pot ser *in situ*."""
    import pillow_heif
    heif = pillow_heif.from_pillow(scene((2600, 1300)))
    heif.add_from_pillow(scene((2600, 1300)))
    buf = io.BytesIO()
    heif.save(buf, quality=50)
    result = image_processing_service.process(buf.getvalue(), 'image/heic')
    assert (result.width, result.height) == (2048, 1024) and decoded(result.main_bytes).size == (2048, 1024)


# ---------- reduir primer ----------

def test_les_copies_del_pipeline_son_de_la_imatge_reduida():
    """Memòria: una imatge de 80 MP no es pot copiar unes quantes vegades a mida original."""
    seen = []
    original = ips._strip_metadata
    with patch.object(ips, '_strip_metadata', side_effect=lambda img: seen.append(img.size) or original(img)):
        image_processing_service.process(make_jpeg_with_gps((3000, 2000), orientation=6), 'image/jpeg')
    assert seen == [(1365, 2048)]                                   # reduïda i amb l'orientació EXIF aplicada


def test_png_amb_paleta_i_transparencia_s_interpola_en_color():
    """Pillow redueix una paleta amb «veí més proper»: cal passar-la a RGBA abans."""
    stripes = Image.new('RGBA', (3000, 3000), (0, 0, 0, 0))
    draw = ImageDraw.Draw(stripes)
    for x in range(0, 3000, 2):
        draw.line((x, 0, x, 2999), fill=(255, 255, 255, 255))
    data = encoded(stripes.quantize(4), 'PNG')
    assert decoded(data).mode == 'P'
    result = image_processing_service.process(data, 'image/png', avatar=True)
    out = decoded(result.main_bytes)
    assert out.mode == 'RGBA' and out.size == (512, 512)
    assert 90 < out.getpixel((256, 256))[3] < 165                   # meitat opac, meitat transparent


def test_el_phash_de_la_imatge_reduida_es_el_de_l_original():
    import imagehash
    img = scene((4000, 3000))
    full = imagehash.phash(img)
    for avatar in (False, True):
        result = image_processing_service.process(encoded(img, 'PNG'), 'image/png', avatar=avatar)
        assert imagehash.hex_to_hash(result.phash) - full <= 2       # la moderació tolera 6


def test_imatge_d_un_pixel_d_amplada():
    result = image_processing_service.process(make_png((1, 5000)), 'image/png')
    assert (result.width, result.height) == (1, 2048)


# ---------- moderació fail-closed ----------

def test_si_no_es_pot_calcular_el_phash_no_es_publica():
    with patch('imagehash.phash', side_effect=RuntimeError('dependència trencada')):
        with pytest.raises(MediaRejected) as exc:
            image_processing_service.process(make_png(), 'image/png')
    assert exc.value.reason == 'processing_error'


# ---------- dates impossibles ----------

@pytest.mark.parametrize('value, offset', [
    ('2025:00:00 00:00:00', '+00:00'), ('2025:02:30 10:00:00', '+01:00'), ('2025:02:10 10:00:00', '+99:00'),
    ('0000:00:00 00:00:00', '+00:00'), ('0001:01:01 00:00:00', '+05:00'), ('9999:12:31 23:59:59', '-05:00')])
def test_una_data_exif_impossible_amb_desplacament_es_sense_data(value, offset):
    assert _parse_exif_date(value, offset) is None


@pytest.mark.parametrize('created, expected', [
    ('2024-05-01T10:00:00.000000Z', '2024-05-01T10:00:00+00:00'), ('2024-13-01T10:00:00.000000Z', None),
    ('1904-01-01T00:00:00.000000Z', None)])
def test_creation_time_d_un_video(created, expected):
    stderr = f'    creation_time   : {created}\n  Stream #0:0: Video: h264'.encode()
    with patch.object(ips, '_run', return_value=SimpleNamespace(stderr=stderr)):
        assert ips.probe_video('ffmpeg', 'v.mp4', 0) == (True, expected)


# ---------- formats que Pillow no ha de provar ----------

@pytest.mark.parametrize('fmt, plugin', [('BMP', 'BmpImagePlugin.BmpImageFile'), ('TIFF', 'TiffImagePlugin.TiffImageFile')])
def test_un_format_no_admes_ni_s_arriba_a_descodificar(fmt, plugin):
    data = encoded(scene((40, 30)), fmt)
    with patch(f'PIL.{plugin}._open') as opened, pytest.raises(MediaRejected) as exc:
        ips._open_image(data)
    assert exc.value.reason == 'invalid_type'
    opened.assert_not_called()


# ---------- vídeo ----------

@pytest.mark.slow
def test_video_amb_massa_pixels_per_fotograma_no_arriba_a_descodificar_se(monkeypatch):
    data = make_mp4()                                               # 320x240
    monkeypatch.setattr(Image, 'MAX_IMAGE_PIXELS', 1000)
    with pytest.raises(MediaRejected) as exc:
        image_processing_service.process(data, 'video/mp4')
    assert exc.value.reason == 'invalid_type'                       # el rebutja ffmpeg, no Pillow (`processing_error`)


@pytest.fixture
def ffmpeg_calls(monkeypatch):
    """`(args, kwargs)` de cada execució d'ffmpeg, que es fa de debò."""
    calls, run = [], subprocess.run
    monkeypatch.setattr(ips.subprocess, 'run', lambda args, **kw: calls.append((args, kw)) or run(args, **kw))
    return calls


@pytest.mark.slow
def test_les_tres_crides_a_ffmpeg_tenen_limit_de_pixels_i_un_sol_termini(ffmpeg_calls):
    data = make_mp4()
    ffmpeg_calls.clear()
    image_processing_service.process(data, 'video/mp4')
    assert len(ffmpeg_calls) == 3
    for args, _ in ffmpeg_calls:
        assert args.index('-max_pixels') < args.index('-i')         # opció d'entrada: abans de descodificar
        assert args[args.index('-max_pixels') + 1] == '80000000'
    timeouts = [kwargs['timeout'] for _, kwargs in ffmpeg_calls]
    assert 10 >= timeouts[0] > timeouts[1] > timeouts[2]            # el que gasta una crida no el té la següent


def test_un_ffmpeg_que_supera_el_termini_es_un_error_de_processament():
    with patch.object(ips.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ffmpeg', 1)):
        with pytest.raises(MediaRejected) as exc:
            ips.process_video(b'\x00\x00\x00\x18ftypisom' + b'\x00' * 40)
    assert exc.value.reason == 'processing_error'


@pytest.mark.slow
def test_ffmpeg_no_hereta_els_secrets_del_servei(ffmpeg_calls, monkeypatch):
    monkeypatch.setenv('R2_SECRET_ACCESS_KEY', 'secret')
    data = make_mp4()
    ffmpeg_calls.clear()
    image_processing_service.process(data, 'video/mp4')
    assert len(ffmpeg_calls) == 3
    assert all(set(kwargs['env']) <= {'PATH', 'SYSTEMROOT'} for _, kwargs in ffmpeg_calls)


# ---------- pòster ----------

def full_frame(data, tmp_path):
    """Primer fotograma a mida original, sense passar pel servei."""
    path = tmp_path / 'full.mp4'
    path.write_bytes(data)
    png = subprocess.run([ips._ffmpeg_exe(), '-v', 'error', '-i', str(path), '-frames:v', '1', '-f', 'image2pipe',
                          '-vcodec', 'png', '-'], capture_output=True, check=True).stdout
    return decoded(png)


@pytest.mark.slow
@pytest.mark.parametrize('size', [(320, 240), (1920, 1080)])
def test_el_poster_d_un_video_normal_es_exactament_el_del_fotograma(size, tmp_path):
    data = make_mp4(size='%dx%d' % size)
    result = image_processing_service.process(data, 'video/mp4')
    frame = full_frame(data, tmp_path)
    assert (result.width, result.height) == frame.size == size
    assert result.thumb_bytes == ips._encode_webp(ips._resized(frame, 400))
    assert result.phash == ips.compute_phash(frame)


@pytest.mark.slow
def test_el_poster_d_un_video_4k_es_redueix_abans_de_copiar_lo(tmp_path):
    import imagehash
    data, seen, original = make_mp4(size='3840x2160'), [], ips._strip_metadata
    with patch.object(ips, '_strip_metadata', side_effect=lambda img: seen.append(img.size) or original(img)):
        result = image_processing_service.process(data, 'video/mp4')
    assert seen == [(2048, 1152)]                                   # és el que surt d'ffmpeg
    assert (result.width, result.height) == (3840, 2160)            # la mida és la del vídeo publicat
    assert decoded(result.thumb_bytes).size == (400, 225)
    assert imagehash.hex_to_hash(result.phash) - imagehash.phash(full_frame(data, tmp_path)) <= 2   # se'n toleren 6


@pytest.mark.slow
def test_un_video_girat_conserva_la_mida_amb_que_es_veu(tmp_path):
    source, rotated = tmp_path / 'v.mp4', tmp_path / 'r.mp4'
    source.write_bytes(make_mp4(size='2560x1440'))
    subprocess.run([ips._ffmpeg_exe(), '-v', 'error', '-display_rotation', '90', '-i', str(source), '-c', 'copy',
                    str(rotated)], check=True, capture_output=True)
    result = image_processing_service.process(rotated.read_bytes(), 'video/mp4')
    assert (result.width, result.height) == (1440, 2560)
    assert decoded(result.thumb_bytes).size == (225, 400)


# ---------- text d'ffmpeg amb metadades de l'usuari ----------

def test_llegir_la_sortida_d_ffmpeg_te_cost_lineal():
    """Una sola línia d'1 MB de «Stream #0:0»: la cerca d'abans hi estava minuts (quadràtica)."""
    stderr = b'  Metadata:\n    comment         : ' + b'Stream #0:0 ' * 87_000
    with patch.object(ips, '_run', return_value=SimpleNamespace(stderr=stderr)):
        start = time.monotonic()
        assert ips.probe_video('ffmpeg', 'v.mp4', 0) == (False, None)
    assert time.monotonic() - start < 5                             # triga mil·lisegons


def test_la_sortida_d_ffmpeg_es_llegeix_fins_a_un_limit():
    stderr = b'x' * ips.FFMPEG_LOG_MAX_BYTES + b'\n  Stream #0:0: Video: h264'
    with patch.object(ips, '_run', return_value=SimpleNamespace(stderr=stderr)):
        assert ips.probe_video('ffmpeg', 'v.mp4', 0) == (False, None)


@pytest.mark.parametrize('line, expected', [
    ('  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p, 1920x1080', True),
    ('  Stream #0:1(eng): Video: vp9 (Profile 0), yuv420p(tv), 640x480', True),
    ('  Stream #0:0[0x1](und): Audio: aac (LC) (mp4a / 0x6134706D), 44100 Hz', False),
    ('    comment         : Stream #0:0: Video: h264', False)])       # una metadada no és una pista
def test_quines_linies_son_una_pista_de_video(line, expected):
    stderr = f"Input #0, mov, from 'v.mp4':\r\n{line}\r\n".encode()
    with patch.object(ips, '_run', return_value=SimpleNamespace(stderr=stderr)):
        assert ips.probe_video('ffmpeg', 'v.mp4', 0)[0] is expected


# ---------- JPEG amb moltes passades ----------

def with_scans(data, extra):
    """Repeteix `extra` vegades l'última passada d'un JPEG progressiu."""
    return data[:-2] + data[data.rindex(b'\xff\xda'):-2] * extra + b'\xff\xd9'


def test_un_jpeg_amb_massa_passades_es_rebutja_sense_descodificar_lo():
    data = with_scans(encoded(scene((640, 480)), 'JPEG', progressive=True), 40)
    with patch.object(ips.Image, 'open') as opened, pytest.raises(MediaRejected) as exc:
        image_processing_service.process(data, 'image/jpeg')
    assert exc.value.reason == 'too_large'
    opened.assert_not_called()


def test_un_jpeg_progressiu_normal_es_publica():
    data = encoded(scene((640, 480)), 'JPEG', progressive=True)
    assert data.count(b'\xff\xda') > 5
    trailer = b'\xff\xda' * 1000                                    # p. ex. el vídeo d'una «foto amb moviment»
    result = image_processing_service.process(data + trailer, 'image/jpeg')
    assert (result.width, result.height) == (640, 480)
