"""Pujar els bytes i confirmar-los: què es publica, què es rebutja i què queda fora del fitxer publicat."""
import io
import subprocess
from datetime import datetime

import pillow_heif
import pytest
import requests
from PIL import Image, PngImagePlugin

from apps.core.e2e.plugin import make_image
from apps.core.seeding import seed_id

try:
    from imageio_ffmpeg import get_ffmpeg_exe
    FFMPEG = get_ffmpeg_exe()
except (ImportError, RuntimeError):
    FFMPEG = None

pillow_heif.register_heif_opener()
UNKNOWN = '00000000-0000-7000-8000-000000000000'
URL, CONFIRM = '/media/upload-intents/', '/media/upload-intents/confirm/'
ITEM_FIELDS = {'key', 'url', 'thumb_url', 'media_type', 'width', 'height', 'blurhash', 'creator_uid', 'uploaded_at',
               'taken_at', 'experience_id', 'external_source_url'}
CAMERA = b'CameraSecreta'


def encode(image, fmt, **options):
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **options)
    return buffer.getvalue()


def make_photo(size, taken_at, offset=None, orientation=1):
    """JPEG com el d'un mòbil: model, orientació, data i coordenades GPS."""
    exif = Image.Exif()
    exif[0x0110], exif[0x0112] = CAMERA.decode(), orientation
    exif[0x8825] = {1: 'N', 2: (41.0, 23.0, 10.0), 3: 'E', 4: (2.0, 10.0, 5.0)}
    exif[0x8769] = {36867: taken_at, **({36881: offset} if offset else {})}
    return encode(Image.new('RGB', size, (120, 30, 200)), 'JPEG', exif=exif.tobytes(), comment=CAMERA)


def make_mp4(folder):
    path = folder / 'video.mp4'
    subprocess.run([
        FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=duration=1:size=320x240:rate=10', '-c:v', 'mpeg4',
        '-metadata', 'location=+41.3851+002.1734/', '-metadata', 'creation_time=2024-05-01T10:00:00Z',
        '-metadata', f'comment={CAMERA.decode()}', str(path)], check=True, capture_output=True, timeout=60)
    return path.read_bytes()


def send(client, target, files, **ids):
    """`files`: `[(content_type, bytes o None per no pujar-lo)]`. Retorna els `upload_id` sense confirmar."""
    response = client.post(URL, {
        'target': target, 'rights_confirmed': True, **ids,
        'files': [{'content_type': name, 'size': len(data or b'x')} for name, data in files]})
    assert response.status_code == 201, response.text
    uploads = response.json()['uploads']
    for intent, (_, data) in zip(uploads, files):
        if data is not None:
            put = requests.put(intent['put_url'], data=data, headers=intent['headers'], timeout=60)
            assert put.status_code == 200, put.text
    return [intent['upload_id'] for intent in uploads]


def confirm(client, upload_ids):
    response = client.post(CONFIRM, {'upload_ids': upload_ids})
    assert response.status_code == 200, response.text
    assert set(response.json()) == {'uploaded', 'failed'}
    return response.json()['uploaded'], response.json()['failed']


def stable(item):
    """El mitjà sense les URL, que es tornen a signar a cada resposta."""
    return {name: value for name, value in item.items() if name not in ('url', 'thumb_url')}


def download(url):
    response = requests.get(url, timeout=60)
    assert response.status_code == 200, response.text
    return response


def media_of(client, refuge):
    response = client.get(f'/refuges/{refuge}/media/')
    assert response.status_code == 200, response.text
    return {item['key']: item for item in response.json()['media']}


@pytest.fixture(scope='module')
def refuge(make_refuge):
    return make_refuge()


def test_publica_cada_format_en_webp_i_sense_metadades(make_user, refuge):
    user, other = make_user(), make_user()
    plain = Image.new('RGB', (500, 250), (10, 200, 30))
    text = PngImagePlugin.PngInfo()
    text.add_text('Location', CAMERA.decode())
    ids = send(user, 'refuge', [
        ('image/jpeg', make_photo((2400, 1200), '2024:07:15 10:20:30', '+02:00', orientation=6)),
        ('image/jpeg', make_photo((300, 200), '2024:01:10 08:00:00')),
        ('image/png', encode(plain.convert('RGBA'), 'PNG', pnginfo=text)),
        ('image/webp', encode(plain, 'WEBP', xmp=CAMERA)),
        ('image/heic', encode(plain, 'HEIF')),
        ('image/jpeg', encode(plain, 'PNG')),                           # mal declarat, però és una imatge
    ], refuge_id=refuge)
    uploaded, failed = confirm(user, ids)
    assert failed == []
    assert [(item['width'], item['height']) for item in uploaded] == [(1024, 2048), (300, 200)] + [(500, 250)] * 4
    assert [item['taken_at'] for item in uploaded] == [
        '2024-07-15T10:20:30+02:00', '2024-01-10T08:00:00+01:00', None, None, None, None]   # sense zona: hora de Madrid

    for item in uploaded:
        assert set(item) == ITEM_FIELDS
        assert (item['media_type'], item['creator_uid'], item['experience_id']) == ('image', user.uid, None)
        assert item['key'].startswith(f'refugis-lliures/{refuge}/') and item['key'].endswith('.webp')
        assert item['blurhash']
        assert datetime.fromisoformat(item['uploaded_at']).utcoffset()
        for url, longest in ((item['url'], 2048), (item['thumb_url'], 400)):
            published = download(url)
            assert published.headers['Content-Type'] == 'image/webp'
            for secret in (CAMERA, b'EXIF', b'Exif', b'XMP ', b'ICCP'):
                assert secret not in published.content
            image = Image.open(io.BytesIO(published.content))
            assert image.format == 'WEBP' and not image.getexif()
            assert max(image.size) == min(longest, max(item['width'], item['height']))
            assert (image.width < image.height) == (item['width'] < item['height'])

    listed = media_of(other, refuge)
    assert {item['key']: stable(item) for item in uploaded}.items() <= {
        key: stable(item) for key, item in listed.items()}.items()
    keys = {item['key'] for item in uploaded}
    assert keys <= {item['key'] for item in other.get(f'/refuges/{refuge}/').json()['images_metadata']}
    assert keys == set(user.get(f'/users/{user.uid}/').json()['uploaded_photos_keys'])


def test_rebuig_per_fitxer_i_la_resta_es_publica(user, refuge):
    good = make_image(size=(64, 48))
    ids = send(user, 'refuge', [
        ('image/jpeg', good),
        ('image/jpeg', None),
        ('image/jpeg', b'%PDF-1.7 no es cap imatge'),
        ('image/jpeg', b'x'),
        ('image/png', encode(Image.new('RGB', (20, 20)), 'GIF')),
        ('image/jpeg', good[:len(good) // 2]),
        ('video/mp4', good),
        ('image/jpeg', b'\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42' + b'\x00' * 40),
        ('image/png', encode(Image.new('1', (10_000, 8_001)), 'PNG')),                 # bomba de descompressió
    ], refuge_id=refuge)
    reasons = ['missing_object', *['invalid_type'] * 6, 'too_large']
    uploaded, failed = confirm(user, ids)
    assert failed == [{'upload_id': upload_id, 'reason': reason} for upload_id, reason in zip(ids[1:], reasons)]
    assert [(item['width'], item['height']) for item in uploaded] == [(64, 48)]

    again, failed_again = confirm(user, ids)
    assert failed_again == failed
    assert [stable(item) for item in again] == [stable(item) for item in uploaded]
    mine = [item for item in media_of(user, refuge).values() if item['creator_uid'] == user.uid]
    assert [item['key'] for item in mine] == [uploaded[0]['key']]                      # cap duplicat ni cap rebutjat


def test_la_mida_real_mana_sobre_la_declarada(user, refuge):
    response = user.post(URL, {'target': 'refuge', 'refuge_id': refuge, 'rights_confirmed': True,
                               'files': [{'content_type': 'image/jpeg', 'size': 1000}]})
    intent = response.json()['uploads'][0]
    requests.put(intent['put_url'], data=bytes(15 * 1024 * 1024 + 1), headers=intent['headers'], timeout=90)
    assert confirm(user, [intent['upload_id']]) == ([], [{'upload_id': intent['upload_id'], 'reason': 'too_large'}])


def test_nomes_compta_l_intent_propi_i_una_sola_vegada(make_user, refuge):
    owner, other = make_user(), make_user()
    upload_id, = send(owner, 'refuge', [('image/jpeg', make_image(size=(64, 48)))], refuge_id=refuge)
    for client, wrong in ((other, upload_id), (owner, UNKNOWN), (owner, 'no-es-un-uuid'),
                          (owner, str(seed_id('intent-pendent')))):
        assert confirm(client, [wrong]) == ([], [{'upload_id': wrong, 'reason': 'missing_object'}])

    spellings = [upload_id, upload_id.upper(), upload_id.replace('-', ''), f'urn:uuid:{upload_id}', f'{{{upload_id}}}']
    uploaded, failed = confirm(owner, spellings)
    assert (len(uploaded), failed) == (1, [])

    path = f"/refuges/{refuge}/media/{uploaded[0]['key']}/"
    assert other.delete(path).status_code == 403
    assert owner.delete(path).status_code == 200
    for url in (uploaded[0]['url'], uploaded[0]['thumb_url']):
        assert requests.get(url, timeout=60).status_code == 404
    assert confirm(owner, [upload_id]) == ([], [{'upload_id': upload_id, 'reason': 'missing_object'}])


def test_es_pot_pujar_despres_d_un_missing_object(user, refuge):
    intent = user.post(URL, {'target': 'refuge', 'refuge_id': refuge, 'rights_confirmed': True,
                             'files': [{'content_type': 'image/jpeg', 'size': 10}]}).json()['uploads'][0]
    assert confirm(user, [intent['upload_id']])[1][0]['reason'] == 'missing_object'
    requests.put(intent['put_url'], data=make_image(size=(64, 48)), headers=intent['headers'], timeout=60)
    uploaded, failed = confirm(user, [intent['upload_id']])
    assert (len(uploaded), failed) == (1, [])


def test_les_fotos_d_una_experiencia_surten_a_tot_arreu(make_user, admin, refuge):
    owner = make_user()
    response = owner.post('/experiences/', {'refuge_id': refuge, 'comment': 'Amb fotos', 'condition': 3})
    experience = response.json()['experience']['id']
    own, = confirm(owner, send(owner, 'experience', [('image/jpeg', make_image(size=(64, 48)))],
                               experience_id=experience))[0]
    by_admin, = confirm(admin, send(admin, 'experience', [('image/jpeg', make_image(size=(64, 48)))],
                                    experience_id=experience))[0]
    assert (own['creator_uid'], own['experience_id']) == (owner.uid, experience)
    assert (by_admin['creator_uid'], by_admin['experience_id']) == (admin.uid, experience)

    listed = next(item for item in owner.get('/experiences/', params={'refuge_id': refuge}).json()['experiences']
                  if item['id'] == experience)
    assert {item['key'] for item in listed['images_metadata']} == {own['key'], by_admin['key']}
    assert stable(media_of(owner, refuge)[own['key']]) == stable(own)


def test_l_avatar_es_publica_i_el_nou_substitueix_l_anterior(make_user):
    user, other = make_user(), make_user()
    first_id, = send(user, 'avatar', [('image/jpeg', make_photo((1000, 500), '2024:07:15 10:20:30'))])
    (first,), failed = confirm(user, [first_id])
    assert failed == []
    assert set(first) == ITEM_FIELDS
    assert first['key'].startswith(f'users-avatars/{user.uid}/')
    assert (first['width'], first['height'], first['creator_uid']) == (512, 256, user.uid)
    assert (first['taken_at'], first['experience_id'], first['thumb_url']) == (None, None, first['url'])
    published = download(first['url']).content
    assert CAMERA not in published and Image.open(io.BytesIO(published)).size == (512, 256)
    assert stable(confirm(user, [first_id])[0][0]) == stable(first)
    for client in (user, other):
        assert stable(client.get(f'/users/{user.uid}/').json()['avatar_metadata']) == stable(first)

    broken, = send(user, 'avatar', [('image/png', b'no es cap imatge')])
    assert confirm(user, [broken])[1] == [{'upload_id': broken, 'reason': 'invalid_type'}]
    assert user.get(f'/users/{user.uid}/').json()['avatar_metadata']['key'] == first['key']   # conserva el que tenia

    (second,), _ = confirm(user, send(user, 'avatar', [('image/webp', make_image('WEBP', (64, 64)))]))
    assert other.get(f'/users/{user.uid}/').json()['avatar_metadata']['key'] == second['key'] != first['key']
    assert requests.get(first['url'], timeout=60).status_code == 404
    assert confirm(user, [first_id]) == ([], [{'upload_id': first_id, 'reason': 'missing_object'}])


def test_video(user, refuge, tmp_path):
    if FFMPEG is None:                                                                 # el servidor tampoc no en té
        upload_id, = send(user, 'refuge', [('video/mp4', b'\x00\x00\x00\x18ftypisom' + b'\x00' * 40)], refuge_id=refuge)
        assert confirm(user, [upload_id])[1] == [{'upload_id': upload_id, 'reason': 'processing_error'}]
        return
    data = make_mp4(tmp_path)
    assert CAMERA in data
    (video,), failed = confirm(user, send(user, 'refuge', [('video/mp4', data)], refuge_id=refuge))
    assert failed == []
    assert set(video) == ITEM_FIELDS and video['key'].endswith('.mp4')
    assert (video['media_type'], video['width'], video['height']) == ('video', 320, 240)
    assert video['taken_at'] == '2024-05-01T12:00:00+02:00'                            # la data del vídeo és UTC
    published = download(video['url'])
    assert published.headers['Content-Type'] == 'video/mp4'
    assert CAMERA not in published.content and b'41.3851' not in published.content
    assert Image.open(io.BytesIO(download(video['thumb_url']).content)).size == (320, 240)
