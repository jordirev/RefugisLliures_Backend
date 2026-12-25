"""Fotos d'un refugi: on surten, qui les veu i qui les pot esborrar."""
import pytest
import requests

from apps.core.e2e.plugin import make_image
from apps.core.seeding import seed_id, seed_uid
from apps.core.timezone_utils import get_madrid_today

UNKNOWN = '00000000-0000-7000-8000-000000000000'
NOT_FOUND, NOT_OWNER = 'Mitjà no trobat', "Només l'autor del mitjà o un administrador el poden eliminar"
SIGNED = ('url', 'thumb_url')


def media_url(refuge, key=None):
    return f'/refuges/{refuge}/media/' + (f'{key}/' if key else '')


def media_of(client, refuge):
    response = client.get(media_url(refuge))
    assert response.status_code == 200, response.text
    assert set(response.json()) == {'media'}
    return response.json()['media']


def keys(client, refuge):
    return [item['key'] for item in media_of(client, refuge)]


def publish(upload, client, refuge):
    response = upload(client, 'refuge', [make_image(size=(64, 48))], refuge_id=refuge)
    assert response.status_code == 200, response.text
    assert response.json()['failed'] == []
    return response.json()['uploaded'][0]


def stable(item):
    """El mitjà sense les URL, que es tornen a signar a cada resposta."""
    return {name: value for name, value in item.items() if name not in SIGNED}


@pytest.fixture(scope='module')
def owner(make_user):
    return make_user()


@pytest.fixture(scope='module')
def gallery(make_refuge):
    return make_refuge()


def test_les_dades_de_les_seeds_es_llegeixen_per_l_api(seeded, admin):
    """Una foto oculta o retirada només la veuen l'autor i els admins."""
    anna, biel, hidden, removed = photos = [
        str(seed_id(name)) for name in ('foto-anna', 'foto-biel', 'foto-oculta', 'foto-retirada')]

    def names(client, refuge):                                 # altres seeds també pengen fotos al `llac`
        return {key.rsplit('/', 1)[1].removesuffix('.webp') for key in keys(client, seed_id(refuge))} & set(photos)

    assert names(seeded('carla'), 'llac') == {anna, biel} == names(seeded('biel'), 'llac')
    assert names(seeded('anna'), 'llac') == {anna, biel, hidden} == names(admin, 'llac')
    assert names(seeded('anna'), 'cim') == set()
    assert names(seeded('biel'), 'cim') == {removed} == names(admin, 'cim')


def test_una_foto_surt_a_tot_arreu_i_desapareix_en_esborrar_la(owner, gallery, upload, seeded, anonymous):
    first, second = publish(upload, owner, gallery), publish(upload, owner, gallery)
    items = media_of(seeded('carla'), gallery)
    assert [item['key'] for item in items] == [second['key'], first['key']]                      # la més recent, primer
    item = items[0]
    assert item == {
        'key': item['key'], 'url': item['url'], 'thumb_url': item['thumb_url'], 'media_type': 'image', 'width': 64,
        'height': 48, 'blurhash': second['blurhash'], 'creator_uid': owner.uid, 'uploaded_at': second['uploaded_at'],
        'taken_at': None, 'experience_id': None, 'external_source_url': None}
    assert item['key'].startswith(f'refugis-lliures/{gallery}/')
    assert item['uploaded_at'].startswith(get_madrid_today().isoformat())
    for name in SIGNED:
        assert requests.get(item[name], timeout=60).headers['Content-Type'] == 'image/webp'

    detail = seeded('carla').get(f'/refuges/{gallery}/').json()
    assert [stable(i) for i in detail['images_metadata']] == [stable(i) for i in items]
    found = seeded('carla').get('/refuges/', params={'name': detail['name']}).json()['results']
    images = next(refuge['images_metadata'] for refuge in found if refuge['id'] == gallery)
    assert [stable(i) for i in images] == [stable(items[0])]                                       # només la portada
    assert 'images_metadata' not in anonymous.get(f'/refuges/{gallery}/').json()

    response = owner.delete(media_url(gallery, second['key']))
    assert response.status_code == 200
    assert response.json() == {'success': True, 'message': 'Mitjà eliminat correctament', 'key': second['key']}
    assert keys(owner, gallery) == [first['key']]
    for name in SIGNED:
        assert requests.get(item[name], timeout=60).status_code == 404               # ni fitxer ni miniatura
    assert owner.delete(media_url(gallery, second['key'])).status_code == 403                    # ja no hi és
    assert owner.delete(media_url(gallery, first['key'])).status_code == 200


def test_qui_pot_esborrar_una_foto(owner, gallery, upload, seeded, admin, anonymous, login):
    key = publish(upload, owner, gallery)['key']
    assert anonymous.delete(media_url(gallery, key)).status_code == 401
    response = login(seed_uid('sense-perfil')).delete(media_url(gallery, key))
    assert (response.status_code, response.json()['code']) == (403, 'profile_required')
    for other in ('carla', 'bloquejat', 'sense-edat'):
        response = seeded(other).delete(media_url(gallery, key))
        assert (response.status_code, response.json()) == (403, {'error': NOT_OWNER})
    for refuge in (seed_id('vall'), UNKNOWN, 'no-es-un-uuid'):                 # la foto és d'un altre refugi
        assert owner.delete(media_url(refuge, key)).status_code == 403
        assert admin.delete(media_url(refuge, key)).status_code == 404
    assert key in keys(owner, gallery)

    assert admin.delete(media_url(gallery, key)).status_code == 200
    assert key not in keys(owner, gallery)
    response = admin.delete(media_url(gallery, key))
    assert (response.status_code, response.json()) == (404, {'error': NOT_FOUND})


def test_una_foto_denunciada_nomes_la_veuen_l_autor_i_l_admin(make_user, owner, gallery, upload, admin):
    key, reporter = publish(upload, owner, gallery)['key'], make_user()
    assert key in keys(reporter, gallery)
    response = reporter.post('/media/reports/', {'refuge_id': gallery, 'media_key': key, 'reason': 'my_image'})
    assert (response.status_code, response.json()['media_hidden']) == (201, True)
    assert key not in keys(reporter, gallery)
    assert key not in str(reporter.get(f'/refuges/{gallery}/').json()['images_metadata'])
    response = reporter.delete(media_url(gallery, key))
    assert (response.status_code, response.json()) == (403, {'error': NOT_FOUND})       # ni se'n sap l'existència
    assert key in keys(owner, gallery) and key in keys(admin, gallery)
    assert owner.delete(media_url(gallery, key)).status_code == 200


@pytest.mark.parametrize('key', ['x.webp', 'refuges/x/no-existeix.webp', 'a%00b', '%F0%9F%8F%94'])
def test_esborrar_una_foto_inexistent(seeded, admin, key):
    llac = seed_id('llac')
    response = seeded('anna').delete(media_url(llac, key))
    assert (response.status_code, response.json()) == (403, {'error': NOT_FOUND})
    response = admin.delete(media_url(llac, key))
    assert (response.status_code, response.json()) == (404, {'error': NOT_FOUND})


def test_llistar_demana_token_perfil_i_un_refugi_que_existeixi(anonymous, login, seeded):
    llac = seed_id('llac')
    assert anonymous.get(media_url(llac)).status_code == 401
    response = login(seed_uid('sense-perfil')).get(media_url(llac))
    assert (response.status_code, response.json()['code']) == (403, 'profile_required')
    for who in ('bloquejat', 'sense-edat'):
        assert seeded(who).get(media_url(llac)).status_code == 200
    for refuge in (UNKNOWN, 'no-es-un-uuid'):
        response = seeded('anna').get(media_url(refuge))
        assert (response.status_code, response.json()) == (404, {'error': 'Refugi not found'})


def test_no_es_pot_pujar_per_aqui(seeded, gallery):
    """La pujada multipart antiga ja no existeix: només `/media/upload-intents/`."""
    files = {'files[]': ('foto.jpg', b'\xff\xd8\xff', 'image/jpeg')}
    assert seeded('anna').post(media_url(gallery), files=files).status_code == 405
    assert seeded('anna').get(media_url(gallery, 'x.webp')).status_code == 405
    assert media_of(seeded('anna'), gallery) == []
