"""Fotos d'una experiència: s'adjunten amb una pujada, surten a la galeria del refugi i se'n van amb l'experiència."""
import secrets
from datetime import timedelta

import requests

from apps.core.e2e.plugin import make_image
from apps.core.seeding import seed_uid
from apps.core.timezone_utils import get_madrid_today

from .test_experiences import edit, experiences_of, share, url_of


def keys(media):
    return [item['key'] for item in media]


def gallery(client, refuge):
    response = client.get(f'/refuges/{refuge}/media/')
    assert response.status_code == 200, response.text
    return response.json()['media']


def attach(upload, client, experience, count=1):
    response = upload(client, 'experience', files=[make_image(size=(120, 80)) for _ in range(count)],
                      experience_id=experience['id'])
    assert response.status_code == 200, response.text
    assert response.json()['failed'] == []
    return response.json()['uploaded']


def is_stored(item):
    codes = {requests.get(item[url], timeout=60).status_code for url in ('url', 'thumb_url')}
    assert codes in ({200}, {404})
    return codes == {200}


def report(client, refuge, key, reason):
    response = client.post('/media/reports/', {'refuge_id': refuge, 'media_key': key, 'reason': reason})
    assert response.status_code == 201, response.text
    return response.json()


def test_les_fotos_van_de_l_experiencia_a_la_galeria_i_desapareixen_amb_ella(make_user, refuge, upload):
    author, visitor = make_user(), make_user()
    experience, other = share(author, refuge), share(visitor, refuge)
    photos = attach(upload, author, experience, 2)
    for photo in photos:
        assert {k: v for k, v in photo.items() if k not in ('url', 'thumb_url', 'blurhash', 'uploaded_at')} == {
            'key': photo['key'], 'media_type': 'image', 'width': 120, 'height': 80, 'creator_uid': author.uid,
            'taken_at': None, 'experience_id': experience['id'], 'external_source_url': None}
        assert is_stored(photo)
    newest_first = sorted(photos, key=lambda photo: (photo['uploaded_at'], photo['key']), reverse=True)

    listed = {e['id']: keys(e['images_metadata']) for e in experiences_of(visitor, refuge)}
    assert listed == {experience['id']: keys(newest_first), other['id']: []}
    assert keys(edit(author, experience, comment='Amb fotos')['images_metadata']) == keys(newest_first)
    assert keys(gallery(visitor, refuge)) == keys(newest_first)
    assert keys(visitor.get(f'/refuges/{refuge}/').json()['images_metadata']) == keys(newest_first)
    assert set(author.get(f'/users/{author.uid}/').json()['uploaded_photos_keys']) == set(keys(photos))

    # Als refugis visitats hi surt la foto de l'experiència mentre existeix
    assert visitor.post(f'/users/{visitor.uid}/visited-refuges/', {'refuge_id': refuge}).status_code == 200
    visited = visitor.get(f'/users/{visitor.uid}/visited-refuges/').json()['results']
    assert keys(visited[0]['images_metadata']) == keys(newest_first[:1])

    # Es poden treure d'una en una, i només les pròpies
    removed, kept = photos
    assert visitor.delete(f"/refuges/{refuge}/media/{removed['key']}/").status_code == 403
    assert author.delete(f"/refuges/{refuge}/media/{removed['key']}/").status_code == 200
    listed = {e['id']: keys(e['images_metadata']) for e in experiences_of(visitor, refuge)}
    assert listed == {experience['id']: [kept['key']], other['id']: []}

    direct = upload(visitor, 'refuge', files=[make_image(size=(120, 80))], refuge_id=refuge).json()['uploaded'][0]
    assert direct['experience_id'] is None
    assert author.delete(url_of(experience)).status_code == 200
    assert keys(gallery(visitor, refuge)) == [direct['key']]                               # la foto del refugi es queda
    assert author.get(f'/users/{author.uid}/').json()['uploaded_photos_keys'] == []
    visited = visitor.get(f'/users/{visitor.uid}/visited-refuges/').json()['results']
    assert (visited[0]['id'], keys(visited[0]['images_metadata'])) == (refuge, [direct['key']])
    assert not is_stored(removed) and not is_stored(kept) and is_stored(direct)


def test_una_pujada_a_mitges_no_ressuscita_l_experiencia_esborrada(user, refuge):
    experience = share(user, refuge)
    response = user.post('/media/upload-intents/', {
        'target': 'experience', 'rights_confirmed': True, 'experience_id': experience['id'],
        'files': [{'content_type': 'image/jpeg', 'size': 1000}]})
    assert response.status_code == 201
    upload_id = response.json()['uploads'][0]['upload_id']
    assert user.delete(url_of(experience)).status_code == 200
    response = user.post('/media/upload-intents/confirm/', {'upload_ids': [upload_id]})
    assert response.json() == {'uploaded': [], 'failed': [{'upload_id': upload_id, 'reason': 'missing_object'}]}


def test_la_foto_amagada_d_un_admin_tambe_s_esborra_amb_l_experiencia(make_user, login, refuge, upload):
    author, visitor = make_user(), make_user()
    boss = login(seed_uid(f'e2e-{secrets.token_hex(6)}'), admin=True)
    assert boss.post('/users/', {'username': 'E2E admin', 'birth_date': '1990-01-01'}).status_code == 201
    experience = share(author, refuge)
    photo, = attach(upload, boss, experience)                        # un admin en pot afegir a la d'un altre
    assert (photo['creator_uid'], photo['experience_id']) == (boss.uid, experience['id'])
    assert author.delete(f"/refuges/{refuge}/media/{photo['key']}/").status_code == 403

    def seen_by(client):
        return keys(experiences_of(client, refuge)[0]['images_metadata'])

    assert seen_by(author) == seen_by(visitor) == [photo['key']]
    assert report(visitor, refuge, photo['key'], 'my_image')['media_hidden'] is True
    assert (seen_by(author), seen_by(visitor), seen_by(boss)) == ([], [], [photo['key']])
    assert edit(author, experience, comment='Sense foto')['images_metadata'] == []

    assert author.delete(url_of(experience)).status_code == 200
    assert gallery(boss, refuge) == []
    assert not is_stored(photo)


def test_un_usuari_bloquejat_encara_pot_esborrar_el_que_es_seu(make_user, admin, refuge, upload):
    author, reporter = make_user(), make_user()
    experience = share(author, refuge)
    doubt = author.post('/doubts/', {'refuge_id': refuge, 'message': 'Hi ha aigua?'}).json()
    answer = author.post(f"/doubts/{doubt['id']}/answers/", {'message': 'Sí'}).json()
    when = (get_madrid_today() + timedelta(days=6)).isoformat()
    visit = f'/refuges/{refuge}/visits/{when}/'
    assert author.post(visit, {'num_visitors': 2}).status_code == 201
    response = author.post('/renovations/', {'refuge_id': refuge, 'ini_date': when, 'fin_date': when,
                                             'description': 'Teulada', 'group_link': 'https://seed.invalid/grup'})
    renovation = f"/renovations/{response.json()['id']}/"
    photos = attach(upload, author, experience, 3)
    for strike, photo in enumerate(photos, start=1):
        pending = report(reporter, refuge, photo['key'], 'violence_gore')
        response = admin.patch(f"/admin/media-reports/{pending['id']}/", {
            'action': 'remove_and_strike', 'statement': 'Prova e2e'})
        assert (response.status_code, response.json()['strikes']) == (200, strike)
    assert response.json()['user_blocked'] is True

    for response in (author.patch(url_of(experience), {'condition': 0}),
                     author.post('/experiences/', {'refuge_id': refuge, 'comment': 'Hola', 'condition': 0}),
                     author.post('/doubts/', {'refuge_id': refuge, 'message': 'Hola'}),
                     author.post(f"/doubts/{doubt['id']}/answers/", {'message': 'Hola'}),
                     author.patch(visit, {'num_visitors': 1}), author.patch(renovation, {'description': 'Parets'})):
        assert (response.status_code, response.json()['code']) == (403, 'user_blocked')
    # Les fotos retirades només les veuen l'autor i els admins
    assert experiences_of(reporter, refuge)[0]['images_metadata'] == []
    assert set(keys(experiences_of(author, refuge)[0]['images_metadata'])) == set(keys(photos))

    assert author.delete(visit).status_code == 200
    assert reporter.get(f'/refuges/{refuge}/visits/').json() == {'result': []}
    assert author.delete(renovation).status_code == 204
    assert author.delete(f"/doubts/{doubt['id']}/answers/{answer['id']}/").status_code == 204
    assert author.delete(f"/doubts/{doubt['id']}/").status_code == 204
    assert author.delete(url_of(experience)).status_code == 200
    assert gallery(admin, refuge) == []
    assert not any(is_stored(photo) for photo in photos)
