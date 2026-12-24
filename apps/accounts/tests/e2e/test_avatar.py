"""Avatar: es puja amb un intent, el veu tothom i només el seu amo el treu."""
import requests

from apps.core.e2e.plugin import make_image
from apps.core.seeding import seed_uid


def avatar_of(client, uid):
    response = client.get(f'/users/{uid}/')
    assert response.status_code == 200, response.text
    return response.json()['avatar_metadata']


def test_posar_i_treure_l_avatar(user, make_user, admin, upload):
    path, other = f'/users/{user.uid}/avatar/', make_user()
    response = user.delete(path)
    assert (response.status_code, response.json()) == (404, {'error': "L'usuari no té cap avatar"})

    first, = upload(user, 'avatar', [make_image(size=(64, 48))]).json()['uploaded']
    assert first['key'].startswith(f'users-avatars/{user.uid}/') and first['key'].endswith('.webp')
    for client in (user, other, admin):
        avatar = avatar_of(client, user.uid)
        assert {key: avatar[key] for key in avatar if not key.endswith('url')} == {
            key: first[key] for key in first if not key.endswith('url')}
        assert (avatar['creator_uid'], avatar['media_type'], avatar['taken_at'], avatar['experience_id']) == (
            user.uid, 'image', None, None)
        assert avatar['thumb_url'] == avatar['url']
    assert requests.get(avatar['url'], timeout=60).status_code == 200

    for client in (other, admin):
        assert client.delete(path).status_code == 403
    assert avatar_of(other, user.uid)['key'] == first['key']

    response = user.delete(path)
    assert (response.status_code, response.content) == (204, b'')
    assert avatar_of(user, user.uid) is None
    assert avatar_of(other, user.uid) is None
    assert requests.get(avatar['url'], timeout=60).status_code == 404
    assert user.delete(path).status_code == 404


def test_qui_no_pot_pujar_si_que_pot_treure_el_seu(seeded):
    for name in ('sense-edat', 'bloquejat'):
        assert seeded(name).delete(f'/users/{seed_uid(name)}/avatar/').status_code == 404         # no en té cap
