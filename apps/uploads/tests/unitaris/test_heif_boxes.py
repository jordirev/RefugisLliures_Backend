"""HEIC fabricats que diuen una mida petita i n'obliguen a descodificar una de gran."""
import io
import struct

import pytest
from PIL import Image

from apps.uploads.media import heif_boxes, image_processing_service as ips
from apps.uploads.media.image_processing_service import MediaRejected

pytestmark = [pytest.mark.unit]

SMALL, BIG = (64, 64), (1280, 960)
SMALL_PIXELS, BIG_PIXELS = 64 * 64, 1280 * 960


def box(kind, *parts, size=None):
    content = b''.join(parts)
    return struct.pack('>I4s', 8 + len(content) if size is None else size, kind) + content


def ispe(size, flags=0):
    return box(b'ispe', struct.pack('>3I', flags, *size))


def clap(size):
    return box(b'clap', struct.pack('>8I', size[0], 1, size[1], 1, 0, 1, 0, 1))


def grid(rows, columns, size):
    return bytes([0, 0, rows - 1, columns - 1]) + struct.pack('>2H', *size)


ALPHA = box(b'auxC', bytes(4), b'urn:mpeg:hevc:2015:auxid:1\0')


def hevc(size, mode='RGB'):
    """(caixa `hvcC`, flux HEVC) d'una imatge."""
    buf = io.BytesIO()
    Image.new(mode, size, 100 if mode == 'L' else (90, 120, 30)).save(buf, 'HEIF', quality=40)
    data = buf.getvalue()
    start = data.index(b'hvcC') - 4
    return data[start:start + int.from_bytes(data[start:start + 4], 'big')], data[data.index(b'mdat') + 4:]


def heif(items, references=(), extra=b''):
    """`items`: (tipus, dades, propietats), numerats des de l'1 (la principal). `references`: (tipus, de, [a])."""
    properties = [prop for item in items for prop in item[2]]
    numbers = iter(range(1, len(properties) + 1))
    ipma = b''.join(struct.pack('>HB', n, len(item[2])) + bytes(next(numbers) for _ in item[2])
                    for n, item in enumerate(items, 1))

    def meta(offset):
        iloc = b''
        for n, item in enumerate(items, 1):
            iloc += struct.pack('>HHIHII', n, 0, offset, 1, 0, len(item[1]))
            offset += len(item[1])
        count = struct.pack('>H', len(items))
        return box(b'meta', bytes(4), box(b'hdlr', bytes(8), b'pict', bytes(13)),
                   box(b'iloc', bytes(4), b'\x44\x40', count, iloc),
                   box(b'iinf', bytes(4), count, *[box(b'infe', struct.pack('>IHH', 2 << 24, n, 0), item[0], b'\0')
                                                   for n, item in enumerate(items, 1)]),
                   box(b'pitm', bytes(4), b'\0\x01'),
                   box(b'iprp', box(b'ipco', *properties), box(b'ipma', bytes(4), struct.pack('>I', len(items)), ipma)),
                   box(b'iref', bytes(4), *[box(kind, struct.pack(f'>{2 + len(to)}H', source, len(to), *to))
                                            for kind, source, to in references]), extra)

    ftyp = box(b'ftyp', b'heic', bytes(4), b'mif1heic')
    return ftyp + meta(len(ftyp) + len(meta(0)) + 8) + box(b'mdat', *[item[1] for item in items])


def coded(size, *properties, mode='RGB', declared=True):
    config, stream = hevc(size, mode)
    return b'hvc1', stream, [*([ispe(size)] if declared else []), config, *properties]


def reason(data):
    with pytest.raises(MediaRejected) as exc:
        ips._open_image(data)
    return exc.value.reason


HIDDEN = {
    'retall': lambda: heif([coded(BIG, clap(SMALL))]),
    'alfa': lambda: heif([coded(SMALL), coded(BIG, ALPHA, mode='L')], [(b'auxl', 2, [1])]),
    'rajola': lambda: heif([(b'grid', grid(1, 1, SMALL), [ispe(SMALL)]), coded(BIG)], [(b'dimg', 1, [2])]),
}


@pytest.mark.parametrize('kind', HIDDEN)
def test_una_imatge_gran_amagada_compta_per_al_limit(monkeypatch, kind):
    data = HIDDEN[kind]()
    assert heif_boxes.decoded_pixels(data) == BIG_PIXELS
    assert ips._open_image(data).size == SMALL                      # el que en diu la capçalera
    monkeypatch.setattr(ips, 'IMAGE_MAX_DECODE_BYTES', 6 * BIG_PIXELS - 1)
    assert reason(data) == 'too_large'


def test_les_rajoles_es_sumen_perque_es_descodifiquen_en_paral_lel():
    data = heif([(b'grid', grid(2, 2, (100, 100)), [ispe((100, 100))]), coded(SMALL)], [(b'dimg', 1, [2] * 4)])
    assert heif_boxes.decoded_pixels(data) == 4 * SMALL_PIXELS
    assert ips._open_image(data).size == (100, 100)


@pytest.mark.parametrize('data', [
    lambda: heif([coded(BIG, clap(SMALL), declared=False)]),
    lambda: heif([coded(SMALL), coded(BIG, ALPHA, mode='L', declared=False)], [(b'auxl', 2, [1])]),
    lambda: heif([(b'iovl', bytes(10) + struct.pack('>2H2h', *SMALL, 0, 0), [ispe(SMALL)]), coded(BIG)],
                 [(b'dimg', 1, [2])]),
    lambda: heif([(b'iden', b'', [ispe(SMALL)]), coded(BIG)], [(b'dimg', 1, [2])]),
], ids=['sense mida', 'alfa sense mida', 'superposició', 'derivada'])
def test_una_imatge_que_no_diu_que_es_descodificara_es_rebutja(data):
    assert reason(data()) == 'invalid_type'


def test_la_mida_amb_flags_o_amb_longitud_de_64_bits_tambe_es_llegeix():
    config, stream = hevc(SMALL)
    long_ispe = box(b'ispe', struct.pack('>Q3I', 28, 0, *SMALL), size=1)
    for prop in (ispe(SMALL, flags=5), long_ispe):
        data = heif([(b'hvc1', stream, [prop, config])])
        assert heif_boxes.decoded_pixels(data) == SMALL_PIXELS and ips._open_image(data).size == SMALL


def test_amb_dues_capcaleres_es_rebutja():
    """libheif fa servir l'última."""
    data = heif([coded(SMALL)])
    start = data.index(b'meta') - 4
    meta = data[start:data.index(b'mdat') - 4]
    assert reason(data + meta) == 'invalid_type'
    assert ips._open_image(data + b'SEFH' * 10).size == SMALL       # alguns mòbils hi afegeixen dades al final


def test_una_capcalera_malmesa_no_dona_cap_altre_error():
    data = heif([coded(SMALL)])
    for position in range(data.index(b'mdat')):
        broken = bytearray(data)
        broken[position] ^= 0xff
        try:
            heif_boxes.decoded_pixels(bytes(broken))
        except (ValueError, IndexError):
            pass


@pytest.mark.parametrize('mode, options', [('RGB', {}), ('RGB', {'tile_size': 512}), ('RGBA', {}), ('L', {})])
def test_els_heic_normals_donen_la_seva_mida(mode, options):
    buf = io.BytesIO()
    Image.new('RGB', (1200, 900), (90, 120, 30)).convert(mode).save(buf, 'HEIF', **options)
    pixels = heif_boxes.decoded_pixels(buf.getvalue())
    assert pixels == (6 * 512 * 512 if options else 1200 * 900)
    assert ips._open_image(buf.getvalue()).size == (1200, 900)
