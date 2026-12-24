"""Intents de pujada: què es pot demanar, qui ho pot fer i quants se'n poden tenir de pendents."""
import pytest
import requests

from apps.core.seeding import seed_id, seed_uid

UNKNOWN = '00000000-0000-7000-8000-000000000000'
URL, CONFIRM = '/media/upload-intents/', '/media/upload-intents/confirm/'
MB = 1024 * 1024
JPEG = {'content_type': 'image/jpeg', 'size': 1000}


def body(target='refuge', files=None, **fields):
    data = {'target': target, 'rights_confirmed': True, 'files': [JPEG] if files is None else files, **fields}
    if target == 'refuge':
        data.setdefault('refuge_id', str(seed_id('llac')))
    return data


def make_experience(client, refuge):
    response = client.post('/experiences/', {'refuge_id': refuge, 'comment': 'Amb fotos', 'condition': 2})
    assert response.status_code == 201, response.text
    return response.json()['experience']['id']


@pytest.fixture(scope='module')
def uploader(make_user):
    """Per als casos que no creen cap intent (no gasten la quota)."""
    return make_user()


def test_forma_de_la_resposta_i_tipus_acceptats(user):
    declared = ['image/jpeg', 'image/jpg', 'IMAGE/PNG; q=1', 'image/webp', 'image/heic', 'image/heif', 'video/mp4',
                'video/quicktime', 'video/webm']
    response = user.post(URL, body(files=[{'content_type': name, 'size': 1} for name in declared], extra='ignorat'))
    assert response.status_code == 201, response.text
    assert set(response.json()) == {'uploads'}
    uploads = response.json()['uploads']
    assert [upload['headers'] for upload in uploads] == [{'Content-Type': name} for name in (
        'image/jpeg', 'image/jpeg', 'image/png', *declared[3:])]                       # normalitzats
    assert len({upload['upload_id'] for upload in uploads}) == len(declared)
    for upload in uploads:
        assert set(upload) == {'upload_id', 'put_url', 'headers', 'expires_in'}
        assert upload['expires_in'] == 600
        assert f"quarantine/{upload['upload_id']}?" in upload['put_url']
        assert user.uid not in upload['put_url']
    signed = requests.utils.unquote(uploads[0]['put_url']).lower()
    # Signats, R2 rebutja un altre tipus o una altra mida.
    assert 'content-length' in signed and 'content-type' in signed and 'x-amz-expires=600' in signed


@pytest.mark.parametrize('content_type, size, code', [
    ('image/jpeg', 15 * MB, 201), ('image/jpeg', 15 * MB + 1, 400), ('video/mp4', 50 * MB, 201),
    ('video/mp4', 50 * MB + 1, 400), ('image/jpeg', 0, 400), ('image/jpeg', -1, 400), ('image/jpeg', 'gran', 400),
    ('image/jpeg', None, 400), ('image/jpeg', 10 ** 30, 400), ('image/gif', 10, 400), ('image/svg+xml', 10, 400),
    ('application/pdf', 10, 400), ('', 10, 400), (None, 10, 400), ('x' * 101, 10, 400),
])
def test_limits_de_tipus_i_mida(uploader, content_type, size, code):
    response = uploader.post(URL, body(files=[{'content_type': content_type, 'size': size}]))
    assert response.status_code == code, response.text
    if code == 400:
        assert (response.json()['error'], set(response.json()['details'])) == ('Dades invàlides', {'files'})


@pytest.mark.parametrize('fields, invalid', [
    ({'target': 'portada'}, 'target'), ({'target': None}, 'target'), ({'target': ['refuge']}, 'target'),
    ({'rights_confirmed': False}, 'rights_confirmed'), ({'rights_confirmed': None}, 'rights_confirmed'),
    ({'rights_confirmed': 'potser'}, 'rights_confirmed'),
    ({'refuge_id': None}, 'refuge_id'), ({'refuge_id': ''}, 'refuge_id'), ({'refuge_id': 'x' * 101}, 'refuge_id'),
    ({'files': []}, 'files'), ({'files': None}, 'files'), ({'files': 'foto.jpg'}, 'files'),
    ({'files': ['foto.jpg']}, 'files'), ({'files': [{}]}, 'files'), ({'files': [JPEG] * 11}, 'files'),
    ({'target': 'experience'}, 'experience_id'),
    ({'target': 'avatar', 'files': [JPEG] * 2}, 'files'),
    ({'target': 'avatar', 'files': [{'content_type': 'video/mp4', 'size': 10}]}, 'files'),
])
def test_cossos_invalids(uploader, fields, invalid):
    response = uploader.post(URL, {**body(), **fields})
    assert response.status_code == 400, response.text
    assert response.json()['error'] == 'Dades invàlides'
    assert set(response.json()['details']) == {invalid}


def test_cos_buit_i_formats_que_no_son_un_objecte_json(uploader):
    response = uploader.post(URL, {})
    assert response.status_code == 400
    assert set(response.json()['details']) == {'target', 'rights_confirmed', 'files'}
    for path in (URL, CONFIRM):
        assert uploader.post(path, [1, 2]).status_code == 400
        assert uploader.post(path, data='{trencat', headers={'Content-Type': 'application/json'}).status_code == 400
        assert uploader.post(path, data='text', headers={'Content-Type': 'text/plain'}).status_code == 415
        for method in ('GET', 'PUT', 'PATCH', 'DELETE'):
            assert uploader.request(method, path).status_code == 405


@pytest.mark.parametrize('upload_ids', [None, [], 'un-id', [None], [''], [{}], ['x' * 129], [UNKNOWN] * 11])
def test_confirmacions_invalides(uploader, upload_ids):
    response = uploader.post(CONFIRM, {'upload_ids': upload_ids})
    assert response.status_code == 400, response.text
    assert set(response.json()) == {'error', 'details'}
    assert set(response.json()['details']) == {'upload_ids'}


def test_refugi_i_experiencia_han_d_existir_i_ser_coherents(make_user, admin, refuge):
    owner, other = make_user(), make_user()
    experience = make_experience(owner, refuge)
    for unknown in (UNKNOWN, 'no-es-un-uuid', 'refugi 🏔'):
        response = owner.post(URL, body(refuge_id=unknown))
        assert (response.status_code, response.json()) == (404, {'error': 'Refugi not found'})
        response = owner.post(URL, body('experience', experience_id=unknown))
        assert (response.status_code, response.json()) == (404, {'error': 'Experience not found'})

    for wrong in (str(seed_id('llac')), 'no-es-un-uuid'):
        response = owner.post(URL, body('experience', experience_id=experience, refuge_id=wrong))
        assert (response.status_code, response.json()) == (400, {'error': "refuge_id no correspon a l'experiència"})
    assert owner.post(URL, body('experience', experience_id=experience, refuge_id=refuge)).status_code == 201
    assert owner.post(URL, body('experience', experience_id=experience)).status_code == 201

    response = other.post(URL, body('experience', experience_id=experience))
    assert (response.status_code, response.json()['code']) == (403, 'not_owner')
    assert admin.post(URL, body('experience', experience_id=experience)).status_code == 201


def test_quota_de_40_intents_pendents(make_user):
    user = make_user()
    uploads = []
    for _ in range(4):
        response = user.post(URL, body(files=[JPEG] * 10))
        assert response.status_code == 201, response.text
        uploads += response.json()['uploads']
    response = user.post(URL, body())
    assert response.status_code == 429
    assert set(response.json()) == {'error', 'code', 'message'}
    assert response.json()['code'] == 'too_many_pending_uploads'
    assert user.post(URL, body('avatar')).status_code == 429                           # compta per usuari, no per destí

    first = uploads[0]
    requests.put(first['put_url'], data=b'no es cap imatge', headers=first['headers'], timeout=60)
    failed = user.post(CONFIRM, {'upload_ids': [first['upload_id'], uploads[1]['upload_id']]}).json()['failed']
    assert [failure['reason'] for failure in failed] == ['invalid_type', 'missing_object']
    assert user.post(URL, body(files=[JPEG] * 2)).status_code == 429                   # n'ha alliberat un: tot o res
    assert user.post(URL, body()).status_code == 201
    assert user.post(URL, body()).status_code == 429
    assert make_user().post(URL, body()).status_code == 201


def test_cal_token(anonymous):
    assert anonymous.post(URL, body()).status_code == 401
    assert anonymous.post(CONFIRM, {'upload_ids': [UNKNOWN]}).status_code == 401


def test_qui_no_pot_pujar(seeded, login):
    clients = {'age_not_confirmed': seeded('sense-edat'), 'user_blocked': seeded('bloquejat'),
               'profile_required': login(seed_uid('e2e-sense-perfil'))}
    for code, client in clients.items():
        for path, data in ((URL, body()), (URL, {}), (CONFIRM, {'upload_ids': [UNKNOWN]})):
            response = client.post(path, data)
            assert response.status_code == 403
            assert (response.json()['error'], response.json()['code']) == (code, code)


def test_la_purga_no_toca_els_intents_vigents(user, refuge, manage):
    pending = user.post(URL, body(refuge_id=refuge)).json()['uploads'][0]
    result = manage('purge_upload_intents')
    assert result.returncode == 0, result.stderr
    assert 'Intents de pujada purgats: ' in result.stdout                             # la seed en porta un de caducat
    requests.put(pending['put_url'], data=b'no es cap imatge', headers=pending['headers'], timeout=60)
    failed = user.post(CONFIRM, {'upload_ids': [pending['upload_id']]}).json()['failed']
    assert failed == [{'upload_id': pending['upload_id'], 'reason': 'invalid_type'}]   # encara hi era
