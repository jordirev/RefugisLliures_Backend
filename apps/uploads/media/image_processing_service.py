"""
ImageProcessingService - Processament autoritatiu de mitjans al servidor.

Tot fitxer pujat (presigned PUT + confirm) passa per aquí abans de
publicar-se:
  1. Detecció del tipus REAL pels magic bytes (no ens refiem del Content-Type declarat).
  2. Obertura real del fitxer (Pillow / pillow-heif per a imatges, ffmpeg per a vídeos).
  3. Imatges: orientació EXIF aplicada, recodificació a WebP (2048 px de costat llarg,
     512 px per a avatars) + miniatura de 400 px, eliminació de TOTES les metadades
     (EXIF/GPS/XMP/IPTC/ICC/dispositiu), extracció de DateTimeOriginal -> taken_at
     (es desa a `refuge_media.taken_at`), blurhash i pHash per a moderació.
  4. Vídeos: remux sense recodificar (-map_metadata -1 -c copy -movflags +faststart)
     i pòster WebP com a miniatura.

Errors: es llança MediaRejected amb reason ∈ {invalid_type, too_large, processing_error}.

Es processa dins la petició: cada fitxer té un límit de feina (píxels, passades d'un JPEG, lectures de Pillow i temps
total i mida de sortida d'ffmpeg).
"""
import hashlib
import io
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import warnings
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Tuple

from PIL import Image, ImageOps

from apps.core.timezone_utils import make_madrid_aware
from apps.uploads.media import heif_boxes

logger = logging.getLogger(__name__)

try:  # HEIC/HEIF
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIF_SUPPORTED = True
except Exception:  # pragma: no cover - depèn de l'entorn
    HEIF_SUPPORTED = False
    logger.warning("pillow-heif no disponible: les imatges HEIC/HEIF es rebutjaran")

# Límit de píxels (bombes de descompressió). 80 MP cobreix càmeres de 48-64 MP.
Image.MAX_IMAGE_PIXELS = 80_000_000
# Memòria per descodificar una imatge (vegeu `_bytes_per_pixel`): la d'un PNG de 80 MP. Amb la resta del procés, el pic
# és d'uns 400 MB. És el que limita els WebP a 20 MP i els HEIC de mòbil a 53 MP.
IMAGE_MAX_DECODE_BYTES = 4 * Image.MAX_IMAGE_PIXELS
# Costat màxim d'un JPEG. Un PNG pot ser més llarg, i una sola fila ja seria tota la imatge (`_resized` va per files)
IMAGE_MAX_EDGE = 65_535
# Píxels de cada franja en reduir
BAND_PIXELS = 1_000_000
# Passades d'un JPEG progressiu (el normal en són unes 10). Cada una recorre tota la imatge encara que ocupi 100 bytes:
# a 80 MP, un fitxer de 300 kB amb 100 passades triga més d'11 s.
JPEG_MAX_SCANS = 32
# Pillow llegeix les capçaleres segment a segment des de Python: 15 MB de segments buits hi estaven més de 30 s. Una
# imatge normal en fa uns centenars; un PNG de 15 MB amb blocs de 1 kB, unes 50.000.
IMAGE_MAX_READS = 200_000
# Cada perfil ICC d'un PNG pot descomprimir 1 MB a partir d'1 kB. El format només en permet un.
PNG_MAX_ICC_PROFILES = 4

# ---------------------------------------------------------------------------
# Límits i llistes blanques (contracte d'API)
# ---------------------------------------------------------------------------
MB = 1024 * 1024
IMAGE_MAX_BYTES = 15 * MB
VIDEO_MAX_BYTES = 50 * MB

MEDIA_TYPE_IMAGE = 'image'
MEDIA_TYPE_VIDEO = 'video'

ALLOWED_IMAGE_CONTENT_TYPES = ('image/jpeg', 'image/png', 'image/webp', 'image/heic', 'image/heif')
# Pillow només prova aquests descodificadors (MPO: el JPEG amb una segona imatge incrustada); la resta ni s'executen
PILLOW_FORMATS = ('JPEG', 'PNG', 'WEBP') + (('HEIF',) if HEIF_SUPPORTED else ())
ALLOWED_VIDEO_CONTENT_TYPES = ('video/mp4', 'video/quicktime', 'video/webm')
CONTENT_TYPE_ALIASES = {'image/jpg': 'image/jpeg', 'image/pjpeg': 'image/jpeg'}

MAIN_MAX_EDGE = 2048
THUMB_MAX_EDGE = 400
AVATAR_MAX_EDGE = 512
WEBP_QUALITY = 80

REASON_MISSING_OBJECT = 'missing_object'
REASON_TOO_LARGE = 'too_large'
REASON_INVALID_TYPE = 'invalid_type'
REASON_PROCESSING_ERROR = 'processing_error'
REASON_MODERATION_BLOCKED = 'moderation_blocked'
REASON_RETRY_LATER = 'retry_later'      # no s'ha arribat a processar: l'intent segueix `pending` (mai es desa a la BD)
FAILURE_REASONS = (REASON_MISSING_OBJECT, REASON_TOO_LARGE, REASON_INVALID_TYPE,
                   REASON_PROCESSING_ERROR, REASON_MODERATION_BLOCKED, REASON_RETRY_LATER)

# Per vídeo: el comparteixen les tres crides (comprovació, remux i pòster)
FFMPEG_TIMEOUT_SECONDS = 10
# La sortida d'ffmpeg porta les metadades de qui puja el fitxer i els errors de cada paquet (poden ser centenars de MB):
# només se'n guarda el principi
FFMPEG_LOG_MAX_BYTES = MB
# Un MP4 pot apuntar mil vegades als mateixos bytes: el remux d'un fitxer de 4 MB en podia escriure centenars. El marge
# és per al contenidor.
REMUX_MAX_BYTES = VIDEO_MAX_BYTES + 5 * MB
# ffmpeg llegeix fitxers de l'usuari: no hereta l'entorn del servei, que porta els secrets. Windows vol SYSTEMROOT.
FFMPEG_ENV_VARS = ('PATH', 'SYSTEMROOT')

# Brands ISO-BMFF (caixa ftyp)
_HEIF_BRANDS = {b'heic', b'heix', b'hevc', b'hevx', b'heim', b'heis', b'hevm', b'hevs', b'mif1', b'msf1'}
_MP4_BRANDS = {b'isom', b'iso2', b'iso3', b'iso4', b'iso5', b'iso6', b'mp41', b'mp42', b'avc1',
               b'dash', b'M4V ', b'mmp4', b'MSNV', b'3gp4', b'3gp5', b'3g2a', b'f4v '}
_QT_BRANDS = {b'qt  '}

# Format de sortida de vídeo per format detectat: (extensió, content type)
_VIDEO_OUTPUT = {
    'mp4': ('.mp4', 'video/mp4'),
    'quicktime': ('.mov', 'video/quicktime'),
    'webm': ('.webm', 'video/webm'),
}


class MediaRejected(Exception):
    """El fitxer no es pot publicar. `reason` és un dels FAILURE_REASONS."""

    def __init__(self, reason: str, message: str = ''):
        super().__init__(message or reason)
        self.reason = reason


@dataclass
class DetectedType:
    kind: str  # 'image' | 'video'
    fmt: str   # 'jpeg' | 'png' | 'webp' | 'heif' | 'mp4' | 'quicktime' | 'webm'


@dataclass
class ProcessedMedia:
    """Resultat del processament, llest per pujar a R2."""
    media_type: str            # 'image' | 'video'
    content_type: str          # content type de la variant principal
    extension: str             # '.webp' | '.mp4' | '.mov' | '.webm'
    main_bytes: bytes
    thumb_bytes: Optional[bytes]
    width: int
    height: int
    blurhash: Optional[str]
    taken_at: Optional[str]
    sha256: str
    phash: Optional[str]

    @property
    def size(self) -> int:
        return len(self.main_bytes)


# ---------------------------------------------------------------------------
# Helpers de tipus
# ---------------------------------------------------------------------------

def normalize_content_type(content_type: Optional[str]) -> str:
    ct = (content_type or '').split(';')[0].strip().lower()
    return CONTENT_TYPE_ALIASES.get(ct, ct)


def kind_for_content_type(content_type: Optional[str]) -> Optional[str]:
    ct = normalize_content_type(content_type)
    if ct in ALLOWED_IMAGE_CONTENT_TYPES:
        return MEDIA_TYPE_IMAGE
    if ct in ALLOWED_VIDEO_CONTENT_TYPES:
        return MEDIA_TYPE_VIDEO
    return None


def max_bytes_for_kind(kind: str) -> int:
    return VIDEO_MAX_BYTES if kind == MEDIA_TYPE_VIDEO else IMAGE_MAX_BYTES


def detect_media_type(data: bytes) -> Optional[DetectedType]:
    """
    Detecta el tipus real a partir dels magic bytes. Només retorna tipus de la llista
    blanca; qualsevol altra cosa (PDF, ZIP, executables, GIF, AVIF, MKV...) -> None.
    """
    if not data or len(data) < 12:
        return None
    head = data[:64]
    if head[:3] == b'\xff\xd8\xff':
        return DetectedType('image', 'jpeg')
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return DetectedType('image', 'png')
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return DetectedType('image', 'webp')
    if head[4:8] == b'ftyp':
        box_size = int.from_bytes(head[0:4], 'big')
        major = head[8:12]
        compat_end = min(max(box_size, 16), len(data), 256)
        compatible = [data[i:i + 4] for i in range(16, compat_end - 3, 4)]
        if major in _HEIF_BRANDS:
            return DetectedType('image', 'heif')
        if major in _QT_BRANDS:
            return DetectedType('video', 'quicktime')
        if major in _MP4_BRANDS:
            return DetectedType('video', 'mp4')
        # Major brand desconegut: mirar els compatibles
        if any(b in _HEIF_BRANDS for b in compatible) and not any(b in _MP4_BRANDS for b in compatible):
            return DetectedType('image', 'heif')
        if any(b in _MP4_BRANDS for b in compatible):
            return DetectedType('video', 'mp4')
        return None
    if head[:4] == b'\x1a\x45\xdf\xa3' and b'webm' in data[:256]:
        return DetectedType('video', 'webm')
    return None


# ---------------------------------------------------------------------------
# Imatges
# ---------------------------------------------------------------------------

_EXIF_IFD = 0x8769
_TAG_DATETIME = 306
_TAG_DATETIME_ORIGINAL = 36867
_TAG_OFFSET_TIME_ORIGINAL = 36881
_EXIF_DATE_RE = re.compile(r'^(\d{4})[:-](\d{2})[:-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})')


def _parse_exif_date(value, offset=None) -> Optional[str]:
    if not value:
        return None
    if isinstance(value, bytes):
        value = value.decode('ascii', errors='ignore')
    match = _EXIF_DATE_RE.match(str(value).strip())
    if not match:
        return None
    y, mo, d, h, mi, s = match.groups()
    if not 1900 <= int(y) <= 2100:    # rellotge sense posar (als límits de `datetime` fallaria el canvi de zona)
        return None
    if isinstance(offset, bytes):
        offset = offset.decode('ascii', errors='ignore')
    offset = str(offset or '').strip()
    if not re.match(r'^[+-]\d{2}:\d{2}$', offset):
        offset = ''
    # Sense desplaçament a l'EXIF: s'assumeix l'hora de Madrid (decisió del PO, 26/10; DST inclòs). Un naïf es
    # desaria com a UTC a `taken_at` (timestamptz) i la foto sortiria 1-2 h desplaçada.
    try:
        taken = datetime.fromisoformat(f"{y}-{mo}-{d}T{h}:{mi}:{s}{offset}")
        return (taken if taken.tzinfo else make_madrid_aware(taken)).isoformat()
    except ValueError:              # data o desplaçament impossibles (p. ex. 2025-02-30, +99:00): sense taken_at
        return None


def extract_taken_at(img: Image.Image) -> Optional[str]:
    """Extreu DateTimeOriginal (o DateTime) de l'EXIF com a ISO 8601."""
    try:
        exif = img.getexif()
        if not exif:
            return None
        exif_ifd = exif.get_ifd(_EXIF_IFD) or {}
        taken = _parse_exif_date(exif_ifd.get(_TAG_DATETIME_ORIGINAL), exif_ifd.get(_TAG_OFFSET_TIME_ORIGINAL))
        return taken or _parse_exif_date(exif.get(_TAG_DATETIME))
    except Exception as e:  # EXIF corrupte: no és motiu de rebuig
        logger.info(f"No s'ha pogut llegir l'EXIF: {e}")
        return None


def _to_rgb(img: Image.Image) -> Image.Image:
    """RGB, o RGBA si té transparència (sense copiar si ja ho és). Abans de reduir: una paleta no es pot interpolar."""
    has_alpha = img.mode in ('RGBA', 'LA', 'PA') or (img.mode == 'P' and 'transparency' in img.info)
    mode = 'RGBA' if has_alpha else 'RGB'
    return img if img.mode == mode else img.convert(mode)


def _strip_metadata(img: Image.Image) -> Image.Image:
    """Retorna una imatge nova només amb els píxels (sense info/EXIF/ICC/XMP)."""
    img = _to_rgb(img)
    return Image.frombytes(img.mode, img.size, img.tobytes())


def _encode_webp(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format='WEBP', quality=WEBP_QUALITY, method=4, exif=b'', icc_profile=None)
    return buf.getvalue()


def _fit(size: Tuple[int, int], max_edge: int) -> Tuple[int, int]:
    """Mida reduïda al costat llarg `max_edge` (mai amplia)."""
    scale = min(1, max_edge / max(size))
    return max(1, round(size[0] * scale)), max(1, round(size[1] * scale))


def _resized(img: Image.Image, max_edge: int) -> Image.Image:
    """
    RGB o RGBA reduïda al costat llarg `max_edge`. El canvi de mode i la reducció horitzontal es fan per franges: a mida
    original només hi ha `img`. No s'usa `thumbnail()`: redueix *in situ* i un HEIF amb diverses imatges torna a la mida
    original al següent `load()`.
    """
    width, height = img.size
    size = _fit(img.size, max_edge)
    if size == img.size:
        return _to_rgb(img)
    rows, narrow = max(1, BAND_PIXELS // width), None
    for top in range(0, height, rows):
        band = _to_rgb(img.crop((0, top, width, min(top + rows, height))))
        if band.mode == 'RGBA':
            band = band.convert('RGBa')             # com fa `resize`, però una sola vegada per als dos eixos
        band = band.resize((size[0], band.height), Image.Resampling.LANCZOS)
        narrow = narrow or Image.new(band.mode, (size[0], height))
        narrow.paste(band, (0, top))
    narrow.info = img.info.copy()                   # l'orientació EXIF encara no s'ha aplicat
    narrow = narrow.resize(size, Image.Resampling.LANCZOS)
    return narrow.convert('RGBA') if narrow.mode == 'RGBa' else narrow


def compute_blurhash(img: Image.Image) -> Optional[str]:
    try:
        import blurhash
        small = img.convert('RGB')
        small.thumbnail((32, 32), Image.Resampling.BILINEAR)
        width, height = small.size
        pixels = list(small.get_flattened_data())
        rows = [[list(pixels[y * width + x]) for x in range(width)] for y in range(height)]
        return blurhash.encode(rows, components_x=4, components_y=3)
    except Exception as e:
        logger.warning(f"No s'ha pogut calcular el blurhash: {e}")
        return None


def compute_phash(img: Image.Image) -> str:
    """Llança si no es pot calcular (fail-closed): sense pHash la moderació només miraria el sha256 exacte."""
    import imagehash
    return str(imagehash.phash(img.convert('RGB')))


# Marcador JPEG amb segment (i el final, EOI). Els altres no porten longitud: farciment, TEM, RSTn, SOI i els reservats
# (0x02-0xBF), que libjpeg se salta entre dues passades: suposar-los-en una amagaria les passades que venen després
_JPEG_MARKER_RE = re.compile(rb'\xff[\xc0-\xcf\xd9-\xfe]')


def _first_scan_components(data: bytes) -> int:
    """
    Components de la primera passada d'un JPEG (0 si no n'hi ha). Amb més de `JPEG_MAX_SCANS` passades, `too_large`.
    Només mira la primera imatge (pot dur-ne més al darrere).
    """
    scans = position = first = 0
    for _ in range(IMAGE_MAX_READS):
        marker = _JPEG_MARKER_RE.search(data, position)
        if not marker or marker.group() == b'\xff\xd9':
            return first
        body = marker.end() + 2
        if marker.group() == b'\xff\xda':
            scans += 1
            first = first or int.from_bytes(data[body:body + 1])
        if scans > JPEG_MAX_SCANS:
            break
        position = marker.end() + int.from_bytes(data[marker.end():body], 'big')
    raise MediaRejected(REASON_TOO_LARGE, "JPEG amb massa passades")


_PNG_ICC_RE = re.compile(rb'(?<=(.{4}))iCCP', re.DOTALL)


def _has_too_many_icc_profiles(data: bytes) -> bool:
    """
    PNG amb més de `PNG_MAX_ICC_PROFILES` perfils. Les lletres «iCCP» també poden sortir, i repetides, dins dels píxels
    comprimits: només compten si la longitud que porten al davant hi cap (si no, Pillow no arriba a llegir el perfil).
    """
    if data.count(b'iCCP') <= PNG_MAX_ICC_PROFILES:
        return False
    fitting = sum(int.from_bytes(match[1]) <= len(data) - match.end() for match in _PNG_ICC_RE.finditer(data))
    return fitting > PNG_MAX_ICC_PROFILES


class _LimitedReader(io.BytesIO):
    """Fitxer en memòria que deixa de llegir-se passades `IMAGE_MAX_READS` lectures (`too_large`)."""

    def __init__(self, data: bytes):
        super().__init__(data)
        self.reads = 0

    def read(self, size=-1):
        self.reads += 1
        if self.reads > IMAGE_MAX_READS:
            raise MediaRejected(REASON_TOO_LARGE, "Imatge amb massa segments")
        return super().read(size)


def _bytes_per_pixel(img: Image.Image, first_scan: int) -> float:
    """Memòria per píxel que demana descodificar una imatge a mida original (mesurada amb cada format)."""
    per_pixel = 4                                   # la imatge de Pillow, sigui quin sigui el mode
    if img.format == 'WEBP':
        per_pixel = 16                              # dues imatges de libwebp, la còpia que en fa Pillow i la imatge
    elif img.format == 'HEIF':
        if 'A' in img.mode.upper():
            per_pixel = 16
        else:                                       # els mòbils fan 4:2:0; la resta pot passar per 16 bits
            per_pixel = 6 if img.info.get('chroma', 420) == 420 else 12     # en gris no hi ha `chroma`
    elif img.format in ('JPEG', 'MPO') and (img.info.get('progressive') or first_scan < img.layers):
        # En diverses passades, libjpeg guarda 2 bytes per coeficient de tota la imatge, encara que es redueixi
        _, horizontal, vertical, _ = zip(*img.layer)
        samples = sum(h * v for h, v in zip(horizontal, vertical))
        per_pixel = 2 * samples / (max(horizontal) * max(vertical))
    return per_pixel


def _open_image(data: bytes, max_edge: int = MAIN_MAX_EDGE) -> Image.Image:
    """
    Obre i descodifica una imatge, traduint errors a MediaRejected. Un JPEG gran es descodifica ja a 1/2, 1/4 o 1/8
    (com a mínim, 1,5 vegades la mida que tindrà).
    """
    first_scan = _first_scan_components(data) if data[:3] == b'\xff\xd8\xff' else 0
    if data[:4] == b'\x89PNG' and _has_too_many_icc_profiles(data):
        raise MediaRejected(REASON_TOO_LARGE, "PNG amb massa perfils ICC")
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        try:
            with Image.open(_LimitedReader(data), formats=PILLOW_FORMATS) as probe:
                pixels = heif_boxes.decoded_pixels(data) if probe.format == 'HEIF' else probe.width * probe.height
                if (_bytes_per_pixel(probe, first_scan) * pixels > IMAGE_MAX_DECODE_BYTES
                        or max(probe.size) > IMAGE_MAX_EDGE):
                    raise MediaRejected(REASON_TOO_LARGE, "Imatge amb massa píxels")
                probe.verify()
            del probe                               # el descodificador WebP reté dues imatges senceres
            img = Image.open(_LimitedReader(data), formats=PILLOW_FORMATS)
            if img.format in ('JPEG', 'MPO'):
                width, height = _fit(img.size, max_edge)
                img.draft(None, (width * 3 // 2, height * 3 // 2))
            img.load()
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise MediaRejected(REASON_TOO_LARGE, "Imatge amb massa píxels")
        except MediaRejected:
            raise
        except Exception as e:
            raise MediaRejected(REASON_INVALID_TYPE, f"No és una imatge vàlida: {e}")
    # MPO: JPEG amb una segona imatge incrustada (previsualització, mapa de guany); només es fa servir la primera
    if img.format not in ('JPEG', 'MPO', 'PNG', 'WEBP', 'HEIF'):
        raise MediaRejected(REASON_INVALID_TYPE, f"Format d'imatge no permès: {img.format}")
    return img


def process_image(data: bytes, max_edge: int = MAIN_MAX_EDGE,
                  thumb_edge: Optional[int] = THUMB_MAX_EDGE) -> ProcessedMedia:
    """
    Recodifica una imatge: orientació aplicada, sense metadades, WebP.

    Raises:
        MediaRejected
    """
    detected = detect_media_type(data)
    if detected is None or detected.kind != 'image':
        raise MediaRejected(REASON_INVALID_TYPE, "Els magic bytes no corresponen a cap imatge permesa")
    if detected.fmt == 'heif' and not HEIF_SUPPORTED:  # pragma: no cover
        raise MediaRejected(REASON_INVALID_TYPE, "HEIC/HEIF no suportat al servidor")

    img = _open_image(data, max_edge)
    try:
        taken_at = extract_taken_at(img)
        # Es redueix abans de res més: cada còpia a mida original d'una imatge de 80 MP són centenars de MB
        img = _resized(img, max_edge)
        try:
            img = ImageOps.exif_transpose(img) or img
        except Exception as e:
            logger.info(f"No s'ha pogut aplicar l'orientació EXIF: {e}")
        clean = _strip_metadata(img)

        main_bytes = _encode_webp(clean)
        thumb_bytes = _encode_webp(_resized(clean, thumb_edge)) if thumb_edge else None

        return ProcessedMedia(
            media_type='image',
            content_type='image/webp',
            extension='.webp',
            main_bytes=main_bytes,
            thumb_bytes=thumb_bytes,
            width=clean.width,
            height=clean.height,
            blurhash=compute_blurhash(clean),
            taken_at=taken_at,
            sha256=hashlib.sha256(data).hexdigest(),
            phash=compute_phash(clean),
        )
    except MediaRejected:
        raise
    except Exception as e:
        logger.error(f"Error processant imatge: {e}")
        raise MediaRejected(REASON_PROCESSING_ERROR, str(e))


# ---------------------------------------------------------------------------
# Vídeos
# ---------------------------------------------------------------------------

# Ancorades a l'inici de línia i amb longitud fitada: el text porta metadades de l'usuari (cost lineal)
_VIDEO_STREAM_RE = re.compile(r'^ *Stream #\d{1,4}:\d{1,4}[^\n]{0,200}?: Video:', re.MULTILINE)
_CREATION_TIME_RE = re.compile(r'^ *creation_time *: (\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})', re.MULTILINE)
_FRAME_SIZE_RE = re.compile(r'^\[Parsed_showinfo_0 @ \w+\] n:[^\n]{0,300}? s:(\d+)x(\d+) ', re.MULTILINE)

# El pòster surt d'ffmpeg ja reduït; `showinfo` n'escriu abans la mida original (amb la rotació aplicada)
_POSTER_FILTER = (f"showinfo,scale=w='min(iw,{MAIN_MAX_EDGE})':h='min(ih,{MAIN_MAX_EDGE})'"
                  ":force_original_aspect_ratio=decrease")


def _ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:  # pragma: no cover - depèn de l'entorn
        raise MediaRejected(REASON_PROCESSING_ERROR, f"ffmpeg no disponible: {e}")


def _run(args, deadline: float) -> subprocess.CompletedProcess:
    """
    Executa ffmpeg fins a l'instant `deadline` (`time.monotonic()`). No és `subprocess.run` perquè guardaria tot el
    `stderr` en memòria: aquí es llegeix sencer (si no, ffmpeg s'aturaria) però se'n guarden `FFMPEG_LOG_MAX_BYTES`.
    """
    env = {name: os.environ[name] for name in FFMPEG_ENV_VARS if name in os.environ}
    log, expired = bytearray(), threading.Event()

    def read_log(stream):
        while chunk := stream.read(65536):
            log.extend(chunk[:FFMPEG_LOG_MAX_BYTES - len(log)])

    def stop():
        expired.set()
        process.kill()

    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=env) as process:
        reader = threading.Thread(target=read_log, args=(process.stderr,), daemon=True)
        killer = threading.Timer(max(0, deadline - time.monotonic()), stop)
        reader.start()
        killer.start()
        try:
            stdout = process.stdout.read()
            reader.join()
            process.wait()
        finally:
            killer.cancel()
    if expired.is_set():
        raise MediaRejected(REASON_PROCESSING_ERROR, "ffmpeg ha superat el temps màxim")
    return subprocess.CompletedProcess(args, process.returncode, stdout, bytes(log))


def _input_args(path: str) -> list:
    """
    Fitxer d'entrada amb les opcions que limiten la memòria de la descodificació, iguals a totes les crides: píxels per
    fotograma i un sol fil (amb més, ffmpeg reserva fotogrames sencers per a cadascun: 1,2 GB amb un vídeo 8K).
    """
    return ['-threads', '1', '-max_pixels', str(Image.MAX_IMAGE_PIXELS), '-i', path]


def probe_video(ffmpeg: str, path: str, deadline: float) -> Tuple[bool, Optional[str]]:
    """
    Comprova amb ffmpeg que el fitxer té una pista de vídeo descodificable.
    (imageio-ffmpeg no inclou ffprobe; `ffmpeg -i` fa el mateix paper.)
    Retorna (té_vídeo, creation_time ISO o None).
    """
    stderr = _run([ffmpeg, '-hide_banner', *_input_args(path)], deadline).stderr.decode('utf-8', errors='ignore')
    has_video = bool(_VIDEO_STREAM_RE.search(stderr))
    taken_at = None
    match = _CREATION_TIME_RE.search(stderr)
    if match and not match.group(1).startswith(('1970', '1904')):
        taken_at = _parse_exif_date(match.group(1), '+00:00')     # `creation_time` de l'MP4/MOV és UTC (ISO BMFF)
    return has_video, taken_at


def process_video(data: bytes) -> ProcessedMedia:
    """
    Remux sense recodificar eliminant metadades + pòster WebP.

    Raises:
        MediaRejected
    """
    detected = detect_media_type(data)
    if detected is None or detected.kind != 'video':
        raise MediaRejected(REASON_INVALID_TYPE, "Els magic bytes no corresponen a cap vídeo permès")
    extension, content_type = _VIDEO_OUTPUT[detected.fmt]
    ffmpeg = _ffmpeg_exe()
    deadline = time.monotonic() + FFMPEG_TIMEOUT_SECONDS

    with tempfile.TemporaryDirectory(prefix='rl-media-') as tmp:
        in_path = os.path.join(tmp, f"in{extension}")
        out_path = os.path.join(tmp, f"out{extension}")
        with open(in_path, 'wb') as fh:
            fh.write(data)

        has_video, taken_at = probe_video(ffmpeg, in_path, deadline)
        if not has_video:
            raise MediaRejected(REASON_INVALID_TYPE, "El fitxer no conté cap pista de vídeo vàlida")

        args = [ffmpeg, '-hide_banner', '-v', 'error', '-y', *_input_args(in_path),
                '-map', '0:v:0', '-map', '0:a?', '-c', 'copy', '-fs', str(REMUX_MAX_BYTES),
                '-map_metadata', '-1', '-map_chapters', '-1', '-fflags', '+bitexact']
        if extension in ('.mp4', '.mov'):
            args += ['-movflags', '+faststart']
        args.append(out_path)
        result = _run(args, deadline)
        if result.returncode != 0 or not os.path.exists(out_path):
            logger.info(f"ffmpeg remux ha fallat: {result.stderr[-500:]!r}")
            raise MediaRejected(REASON_INVALID_TYPE, "No s'ha pogut processar el vídeo")

        if os.path.getsize(out_path) >= REMUX_MAX_BYTES:        # ffmpeg s'atura en passar-se de `-fs`
            raise MediaRejected(REASON_TOO_LARGE, "El vídeo processat és massa gran")

        poster = _run([ffmpeg, '-hide_banner', '-nostats', *_input_args(out_path), '-vf', _POSTER_FILTER,
                       '-frames:v', '1', '-f', 'image2pipe', '-vcodec', 'png', '-'], deadline)
        frame_size = _FRAME_SIZE_RE.search(poster.stderr.decode('utf-8', errors='ignore'))
        if poster.returncode != 0 or not poster.stdout or not frame_size:
            raise MediaRejected(REASON_INVALID_TYPE, "No s'ha pogut extreure cap fotograma del vídeo")

        with open(out_path, 'rb') as fh:
            main_bytes = fh.read()

    try:
        frame = Image.open(io.BytesIO(poster.stdout), formats=('PNG',))
        frame.load()
        clean = _strip_metadata(frame)
        return ProcessedMedia(
            media_type='video',
            content_type=content_type,
            extension=extension,
            main_bytes=main_bytes,
            thumb_bytes=_encode_webp(_resized(clean, THUMB_MAX_EDGE)),
            width=int(frame_size.group(1)),         # la del vídeo publicat, no la del pòster
            height=int(frame_size.group(2)),
            blurhash=compute_blurhash(clean),
            taken_at=taken_at,
            sha256=hashlib.sha256(data).hexdigest(),
            phash=compute_phash(clean),
        )
    except Exception as e:
        logger.error(f"Error generant el pòster del vídeo: {e}")
        raise MediaRejected(REASON_PROCESSING_ERROR, str(e))


# ---------------------------------------------------------------------------
# Punt d'entrada
# ---------------------------------------------------------------------------

class ImageProcessingService:
    """Façana del processament (fàcil de mockejar als tests)."""

    def process(self, data: bytes, declared_content_type: Optional[str], avatar: bool = False) -> ProcessedMedia:
        """
        Valida mida i tipus i processa el fitxer.

        Args:
            data: bytes originals
            declared_content_type: Content-Type declarat pel client
            avatar: True -> només imatges, 512 px i sense miniatura

        Raises:
            MediaRejected
        """
        declared_kind = kind_for_content_type(declared_content_type)
        detected = detect_media_type(data)
        if detected is None:
            raise MediaRejected(REASON_INVALID_TYPE, "Tipus de fitxer no permès (magic bytes)")
        if declared_kind is not None and declared_kind != detected.kind:
            raise MediaRejected(REASON_INVALID_TYPE, "El tipus declarat no coincideix amb el contingut")
        if avatar and detected.kind != 'image':
            raise MediaRejected(REASON_INVALID_TYPE, "L'avatar només pot ser una imatge")
        if len(data) > max_bytes_for_kind(detected.kind):
            raise MediaRejected(REASON_TOO_LARGE, "Fitxer massa gran")

        if detected.kind == 'image':
            if avatar:
                return process_image(data, max_edge=AVATAR_MAX_EDGE, thumb_edge=None)
            return process_image(data)
        return process_video(data)


image_processing_service = ImageProcessingService()
