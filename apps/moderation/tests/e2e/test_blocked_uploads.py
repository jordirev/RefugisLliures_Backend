"""Una pujada que coincideix amb la llista de hashes no es publica i bloqueja el compte."""
import hashlib
import io
import secrets

import imagehash
import pytest
from PIL import Image

from apps.moderation.seeds import BLOCKED_IMAGE, HASH_SOURCE


def random_image():
    """Realment diferent a cada execució: el seu hash es queda a la llista fins que s'esborren les seeds."""
    return Image.frombytes('RGB', (128, 128), secrets.token_bytes(128 * 128 * 3))


def encode(image, fmt):
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def assert_blocked(client, response, admin, refuge, match):
    assert response.status_code == 200, response.text
    assert response.json()['uploaded'] == []
    failure, = response.json()['failed']
    assert failure['reason'] == 'moderation_blocked'
    upload_id = failure['upload_id']

    notice, = client.get(f'/users/{client.uid}/moderation-notices/').json()['notices']  # bloquejat, però el pot llegir
    assert (notice['type'], notice['action'], notice['reason'], notice['automated'], notice['refuge_id']) == (
        'account_blocked', 'upload_blocked', 'child_sexual_abuse', True, refuge)
    reports = {item['id']: item for item in admin.get('/admin/media-reports/').json()['reports']}
    report = reports[notice['report_id']]
    assert (report['reporter_uid'], report['source'], report['priority'], report['reason']) == (
        'system', 'automatic', 'high', 'child_sexual_abuse')
    assert (report['media_key'], report['media'], report['refuge_id'], report['media_creator_uid']) == (
        f'moderation-hold/{upload_id}', None, refuge, client.uid)
    assert match in report['details']

    for path, body in (('/media/upload-intents/confirm/', {'upload_ids': [upload_id]}), ('/media/reports/', {})):
        again = client.post(path, body)
        assert (again.status_code, again.json()['code']) == (403, 'user_blocked')
    profile = client.get(f'/users/{client.uid}/').json()
    assert (profile['avatar_metadata'], profile['uploaded_photos_keys']) == (None, [])


def test_la_imatge_prohibida_de_les_seeds(user, upload, admin, refuge):
    response = upload(user, 'refuge', [BLOCKED_IMAGE], 'image/png', refuge_id=refuge)
    assert_blocked(user, response, admin, refuge, 'sha256, categoria other')
    assert admin.get(f'/refuges/{refuge}/media/').json()['media'] == []


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason='confirm_upload_intents no torna a mirar el bloqueig entre fitxer i fitxer')
def test_un_cop_bloquejat_no_es_publica_res_mes_de_la_mateixa_peticio(user, upload, refuge):
    response = upload(user, 'refuge', [BLOCKED_IMAGE, encode(random_image(), 'PNG')], 'image/png', refuge_id=refuge)
    if response.json()['failed'][0]['reason'] != 'moderation_blocked':
        raise ValueError(f'La imatge prohibida hi ha passat: {response.text}')                  # no és l'error conegut
    assert response.json()['uploaded'] == []


def test_load_hash_blocklist_bloqueja_el_fitxer_exacte_i_les_copies(make_user, upload, admin, manage, tmp_path):
    exact, image = encode(random_image(), 'PNG'), random_image()
    entry = f'{hashlib.sha256(exact).hexdigest()},,csam,{HASH_SOURCE}'
    source = tmp_path / 'hashes.csv'
    similar = f',{imagehash.phash(image)},other,{HASH_SOURCE}'
    source.write_text('\n'.join(['sha256,phash,category,source', entry, entry, similar]), encoding='utf-8')
    result = manage('load_hash_blocklist', str(source))
    assert result.returncode == 0, result.stderr
    assert 'Entrades afegides: 2' in result.stdout and 'Ja existents: 1' in result.stdout

    for data, match in ((exact, 'sha256, categoria csam'), (encode(image, 'JPEG'), 'phash, categoria other')):
        user = make_user()
        assert_blocked(user, upload(user, 'avatar', [data]), admin, None, match)
