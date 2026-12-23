"""Processament de mitjans: formats i metadades reals que abans es rebutjaven, memòria i moderació fail-closed."""
import io
import struct
import subprocess
import sys
import time
import zlib
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageStat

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


@pytest.mark.parametrize('fmt', ['PNG', 'JPEG', 'WEBP', 'HEIF'])
def test_el_phash_de_la_imatge_reduida_es_el_de_l_original(fmt):
    import imagehash
    img = scene((4000, 3000))
    full, data = imagehash.phash(img), encoded(img, fmt)
    for avatar in (False, True):
        result = image_processing_service.process(data, f'image/{fmt.lower()}', avatar=avatar)
        assert imagehash.hex_to_hash(result.phash) - full <= 2       # la moderació tolera 6


def test_un_jpeg_gran_es_descodifica_ja_reduit():
    data = encoded(scene((3200, 2400)), 'JPEG')
    assert ips._open_image(data, 512).size == (800, 600)            # a 1/4: com a mínim, 1,5 vegades 512
    assert ips._open_image(data, 2048).size == (3200, 2400)


@pytest.mark.parametrize('mode, fmt', [('LA', 'PNG'), ('P', 'PNG'), ('RGBA', 'PNG'), ('CMYK', 'JPEG')])
def test_el_canvi_de_mode_no_copia_la_imatge_a_mida_original(mode, fmt):
    """Un PNG de 80 MP en gris i transparència en feia tres còpies senceres: més d'1 GB."""
    data, seen = encoded(scene((3000, 2000)).convert(mode), fmt), []
    original = Image.Image.convert
    with patch.object(Image.Image, 'convert', autospec=True,
                      side_effect=lambda img, *args, **kw: seen.append(img.size) or original(img, *args, **kw)):
        result = image_processing_service.process(data, f'image/{fmt.lower()}')
    assert (result.width, result.height) == (2048, 1365)
    assert seen and (3000, 2000) not in seen


@pytest.mark.parametrize('size', [(3000, 2000), (1500, 2600), (2049, 1)])
@pytest.mark.parametrize('mode', ['RGB', 'RGBA'])
def test_reduir_per_franges_dona_els_mateixos_pixels(mode, size):
    img = scene(size).convert(mode)
    if mode == 'RGBA':
        img.putalpha(Image.linear_gradient('L').resize(size))
    expected = img.resize(ips._fit(size, 1000), Image.Resampling.LANCZOS)
    result = ips._resized(img, 1000)
    assert (result.mode, result.size, result.tobytes()) == (mode, expected.size, expected.tobytes())


@pytest.mark.parametrize('fmt', ['JPEG', 'PNG', 'WEBP', 'HEIF'])
@pytest.mark.parametrize('orientation', [3, 6, 8])
def test_l_orientacio_exif_s_aplica_a_tots_els_formats(fmt, orientation):
    exif = Image.Exif()
    exif[0x0112] = orientation
    img = scene((2000, 1500))
    data = encoded(img, fmt, exif=exif.tobytes())
    result = image_processing_service.process(data, f'image/{fmt.lower()}', avatar=True)
    turned = img.transpose({3: Image.Transpose.ROTATE_180, 6: Image.Transpose.ROTATE_270,
                            8: Image.Transpose.ROTATE_90}[orientation]).resize((result.width, result.height))
    error = ImageStat.Stat(ImageChops.difference(decoded(result.main_bytes).convert('RGB'), turned)).mean
    assert (result.width > result.height) == (orientation == 3) and max(error) < 5


# ---------- memòria per descodificar ----------

@pytest.mark.parametrize('mode, fmt, options, expected', [
    ('RGB', 'PNG', {}, 4), ('LA', 'PNG', {}, 4), ('RGB', 'JPEG', {}, 4), ('CMYK', 'JPEG', {}, 4),
    ('RGB', 'JPEG', {'progressive': True, 'subsampling': '4:2:0'}, 3),
    ('RGB', 'JPEG', {'progressive': True, 'subsampling': '4:4:4'}, 6), ('CMYK', 'JPEG', {'progressive': True}, 8),
    ('RGB', 'WEBP', {}, 16), ('RGB', 'HEIF', {}, 6), ('RGB', 'HEIF', {'chroma': 444}, 12), ('RGBA', 'HEIF', {}, 16)])
def test_el_limit_de_pixels_depen_de_la_memoria_que_demana_el_format(monkeypatch, mode, fmt, options, expected):
    data = encoded(scene((640, 480)).convert(mode), fmt, **options)
    monkeypatch.setattr(ips, 'IMAGE_MAX_DECODE_BYTES', expected * 640 * 480)
    ips._open_image(data)
    monkeypatch.setattr(ips, 'IMAGE_MAX_DECODE_BYTES', expected * 640 * 480 - 1)
    with patch.object(Image.Image, 'load') as load, pytest.raises(MediaRejected) as exc:
        ips._open_image(data)
    assert exc.value.reason == 'too_large'
    load.assert_not_called()


def test_un_jpeg_amb_una_sola_passada_d_un_sol_component_compta_com_a_diverses():
    """libjpeg guarda tota la imatge si la primera passada no porta tots els components, encara que sigui l'única."""
    data = encoded(scene((640, 480)), 'JPEG', subsampling='4:4:4')
    sos = data.index(b'\xff\xda')
    partial = data[:sos] + b'\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00' + data[sos + 14:]
    assert ips._first_scan_components(data) == 3 and ips._first_scan_components(partial) == 1
    assert ips._decode_bytes(decoded(data), 3) == 4 * 640 * 480
    assert ips._decode_bytes(decoded(partial), 1) == 6 * 640 * 480


def test_les_fotos_de_mobil_mes_grans_hi_caben():
    """50 MP (8192x6144) en HEIC i en JPEG; l'app envia WebP de 2048 px."""
    for fmt, size in (('HEIF', (8192, 6144)), ('JPEG', (8192, 6144)), ('JPEG', (9248, 6936)), ('WEBP', (2048, 2048))):
        img = SimpleNamespace(format=fmt, mode='RGB', width=size[0], height=size[1], info={'chroma': 420}, layers=3)
        assert ips._decode_bytes(img, 3) <= ips.IMAGE_MAX_DECODE_BYTES


def test_una_imatge_d_una_sola_fila_massa_llarga_es_rebutja():
    """Es redueix per files: una de 80 milions de píxels seria una còpia sencera."""
    with pytest.raises(MediaRejected) as exc:
        ips._open_image(make_png((65_536, 1)))
    assert exc.value.reason == 'too_large'
    assert ips._open_image(make_png((65_535, 1))).size == (65_535, 1)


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
    """`(args, termini)` de cada execució d'ffmpeg, que es fa de debò."""
    calls, run = [], ips._run
    monkeypatch.setattr(ips, '_run', lambda args, deadline: calls.append((args, deadline)) or run(args, deadline))
    return calls


@pytest.mark.slow
def test_les_tres_crides_a_ffmpeg_tenen_limit_de_pixels_i_un_sol_termini(ffmpeg_calls):
    image_processing_service.process(make_mp4(), 'video/mp4')
    assert len(ffmpeg_calls) == 3 and len({deadline for _, deadline in ffmpeg_calls}) == 1
    for args, _ in ffmpeg_calls:                                    # opcions d'entrada: abans de descodificar
        before = args[:args.index('-i')]
        assert before[before.index('-max_pixels') + 1] == '80000000' and before[before.index('-threads') + 1] == '1'


def python(code):
    """Ordre que executa `code` en lloc d'ffmpeg."""
    return [sys.executable, '-I', '-S', '-c', code]


def test_un_ffmpeg_que_supera_el_termini_s_atura_i_es_un_error_de_processament():
    start = time.monotonic()
    with pytest.raises(MediaRejected) as exc:
        ips._run(python('import time; time.sleep(60)'), start + 0.2)
    assert exc.value.reason == 'processing_error' and time.monotonic() - start < 30


def test_ffmpeg_no_hereta_els_secrets_del_servei(monkeypatch):
    monkeypatch.setenv('R2_SECRET_ACCESS_KEY', 'secret')
    result = ips._run(python('import os; print(*os.environ)'), time.monotonic() + 60)
    names = {name.upper() for name in result.stdout.decode().split()}
    assert result.returncode == 0 and 'PATH' in names and not {'R2_SECRET_ACCESS_KEY', 'DATABASE_URL_APP'} & names


def test_del_text_d_ffmpeg_nomes_se_n_guarda_el_principi(monkeypatch):
    """Un error per paquet poden ser centenars de MB: es llegeix tot (si no, el procés s'aturaria) però no es guarda."""
    monkeypatch.setattr(ips, 'FFMPEG_LOG_MAX_BYTES', 100_000)
    code = "import sys; sys.stderr.write('a' * 100_000 + 'b' * 900_000); sys.stdout.write('fet')"
    result = ips._run(python(code), time.monotonic() + 60)
    assert (result.returncode, result.stdout, result.stderr) == (0, b'fet', b'a' * 100_000)


def with_repeated_samples(data, count, size):
    """MP4 petit amb `count` fotogrames que apunten tots als mateixos `size` bytes."""
    def box(kind, body):
        return struct.pack('>I', len(body) + 8) + kind + body

    def rebuild(boxes, offset):
        out, position = b'', 0
        tables = {b'stts': struct.pack('>4I', 0, 1, count, 512), b'stsz': struct.pack('>3I', 0, size, count),
                  b'stsc': struct.pack('>5I', 0, 1, 1, 1, 1),
                  b'stco': struct.pack('>2I', 0, count) + struct.pack('>I', offset) * count}
        while position < len(boxes):
            length, kind = struct.unpack('>I4s', boxes[position:position + 8])
            body = boxes[position + 8:position + length]
            if kind in (b'moov', b'trak', b'mdia', b'minf', b'stbl'):
                body = rebuild(body, offset)
            if kind not in (b'stss', b'ctts', b'edts'):
                out += box(kind, tables.get(kind, body))
            position += length
        return out

    def find(kind):
        start = data.index(kind) - 4
        return data[start:start + int.from_bytes(data[start:start + 4], 'big')]

    ftyp, moov, frame = find(b'ftyp'), find(b'moov'), find(b'mdat')[8:]
    offset = len(ftyp) + len(rebuild(moov, 0)) + 8
    return ftyp + rebuild(moov, offset) + box(b'mdat', frame[:size].ljust(size, b'\0'))


@pytest.mark.slow
def test_un_video_que_creix_en_refer_lo_es_rebutja():
    """200 kB que apunten 500 vegades als mateixos bytes serien 100 MB publicats (i en memòria)."""
    data = make_mp4(with_metadata=False)
    ok = image_processing_service.process(with_repeated_samples(data, 5, 200_000), 'video/mp4')
    assert ok.size > 1_000_000                                      # el fitxer fabricat és un vídeo vàlid
    evil = with_repeated_samples(data, 500, 200_000)
    assert len(evil) < 250_000
    with pytest.raises(MediaRejected) as exc:
        image_processing_service.process(evil, 'video/mp4')
    assert exc.value.reason == 'too_large'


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


def test_les_passades_no_es_poden_amagar_darrere_d_un_marcador_reservat():
    """
    libjpeg se salta un marcador reservat (`FF 02`) entre dues passades, sense longitud. Si se li'n suposés una, els dos
    bytes següents (`FF DA`) amagarien les passades dels 64 kB que venen després.
    """
    data = encoded(scene((640, 480)), 'JPEG', progressive=True, restart_marker_rows=1)
    last = b'\xff\x02' + data[data.rindex(b'\xff\xda'):-2]
    with pytest.raises(MediaRejected) as exc:
        ips._first_scan_components(data[:-2] + last * 40 + b'\xff\xd9')
    assert exc.value.reason == 'too_large'
    assert ips._first_scan_components(data) == 3


# ---------- fitxers fets de trossos diminuts ----------

def png_chunk(kind, body=b''):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))


def png_with(chunks, before=b'IDAT'):
    data = encoded(scene((64, 64)), 'PNG')
    position = data.index(before) - 4
    return data[:position] + chunks + data[position:]


def many_jpeg_segments():
    data = encoded(scene((64, 64)), 'JPEG')
    return data[:2] + b'\xff\xfe\x00\x02' * ips.IMAGE_MAX_READS + data[2:]


@pytest.mark.parametrize('make', [
    many_jpeg_segments, lambda: png_with(png_chunk(b'prVt') * ips.IMAGE_MAX_READS),
    lambda: png_with(png_chunk(b'prVt') * ips.IMAGE_MAX_READS, before=b'IEND'),
    lambda: png_with(png_chunk(b'iCCP', b'a\0\0' + zlib.compress(b'\0' * 1_000_000)) * 5)])
def test_una_imatge_amb_milers_de_segments_es_rebutja(make):
    """15 MB de segments buits, o de perfils ICC que es descomprimeixen a 1 MB, ocupaven el worker uns 30 s."""
    with pytest.raises(MediaRejected) as exc:
        ips._open_image(make())
    assert exc.value.reason == 'too_large'


def test_les_lletres_iccp_dins_dels_pixels_no_son_un_perfil():
    """Els píxels comprimits poden repetir-les: es rebutjaven PNG correctes."""
    data = png_with(png_chunk(b'prVt', b'\xf9\x40\x7d\x77iCCP' * 10))
    assert image_processing_service.process(data, 'image/png').width == 64


def test_un_png_amb_molts_blocs_petits_es_publica():
    """Alguns codificadors escriuen blocs `IDAT` d'uns pocs kB: 5.000 són una imatge gran normal."""
    data = encoded(scene((640, 480)), 'PNG')
    start = data.index(b'IDAT') - 4
    length = int.from_bytes(data[start:start + 4], 'big')
    body, step = data[start + 8:start + 8 + length], max(1, length // 5000)
    chunks = b''.join(png_chunk(b'IDAT', body[i:i + step]) for i in range(0, length, step))
    result = image_processing_service.process(data[:start] + chunks + data[start + 12 + length:], 'image/png')
    assert (result.width, result.height) == (640, 480)


def test_un_jpeg_progressiu_normal_es_publica():
    data = encoded(scene((640, 480)), 'JPEG', progressive=True)
    assert data.count(b'\xff\xda') > 5
    trailer = b'\xff\xda' * 1000                                    # p. ex. el vídeo d'una «foto amb moviment»
    result = image_processing_service.process(data + trailer, 'image/jpeg')
    assert (result.width, result.height) == (640, 480)
