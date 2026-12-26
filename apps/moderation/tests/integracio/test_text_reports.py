"""
Denúncies de textos (experiències, dubtes i respostes): `POST /api/text-reports/` i `GET`/`PATCH
/api/admin/text-reports/`. Comparteixen taula, decisions, *strikes* i avisos amb les dels mitjans, però una denúncia no
oculta mai el text, i retirar-lo és esborrar-lo.
"""
import pytest
from botocore.exceptions import EndpointConnectionError
from django.db import IntegrityError, connection, transaction
from django.test import override_settings

from apps.core.rls import system_context
from apps.doubts.tests.helpers import make_answer, make_doubt
from apps.moderation.tests.helpers import (
    ADMIN_REPORTS, NOTICE_KEYS, REASONS, ZERO_UUID, QueryCounter, admin_claims, api_delete, api_get, api_patch,
    api_post, audit_rows, count_reports, is_uuid, make_exp_media, make_experience, make_media, make_report, make_user,
    media_key_for, notice_rows, notices_url, resolve_url, sql, user_claims, user_state)

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]

TEXT_REPORTS, ADMIN_TEXT_REPORTS = '/api/text-reports/', '/api/admin/text-reports/'
STATEMENT = 'Insulta una altra persona'
TYPES = ('experience', 'doubt', 'answer')
CSAM = 'child_sexual_abuse'
REPORT_KEYS = {'id', 'content_type', 'content_id', 'text', 'removed_text', 'refuge_id', 'reporter_uid', 'reason',
               'details', 'content_creator_uid', 'status', 'priority', 'created_at', 'resolved_at', 'resolved_by',
               'action', 'statement'}


@pytest.fixture
def texts(world):
    """Un text de cada tipus, tots de `u1`, al primer refugi."""
    refuge = world[0]
    doubt = make_doubt(refuge, 'u1', 'Text de doubt')
    return {'experience': make_experience(refuge, 'u1', 'Text de experience'), 'doubt': doubt,
            'answer': make_answer(make_doubt(refuge, 'u2'), 'u1', 'Text de answer')}


def report(client, content_type, content_id, uid='u2', reason='hate_speech', **extra):
    return api_post(client, TEXT_REPORTS, user_claims(uid),
                    {'content_type': content_type, 'content_id': content_id, 'reason': reason, **extra})


def reported(client, *args, **kwargs):
    response = report(client, *args, **kwargs)
    assert response.status_code == 201, response.content
    return response.json()['id']


def resolve(client, report_id, action='remove', claims=None):
    return api_patch(client, f'{ADMIN_TEXT_REPORTS}{report_id}/', claims or admin_claims('adm'),
                     {'action': action, 'statement': STATEMENT})


def queue(client, status='pending'):
    response = api_get(client, f'{ADMIN_TEXT_REPORTS}?status={status}', admin_claims('adm'))
    assert response.status_code == 200, response.content
    assert response.json()['count'] == len(response.json()['reports'])
    return response.json()['reports']


def exists(content_type, content_id):
    table = {'experience': 'experiences', 'doubt': 'doubts', 'answer': 'answers'}[content_type]
    return bool(sql(f'SELECT 1 FROM activity.{table} WHERE id = %s', [content_id]))


# =================================== denunciar ===================================

@pytest.mark.real_audit_log
@pytest.mark.parametrize('content_type', TYPES)
def test_denunciar_un_text(client, world, texts, content_type):
    response = report(client, content_type, texts[content_type], details='  Mira això ')
    assert response.status_code == 201, response.content
    body = response.json()
    assert is_uuid(body.pop('id')) and body.pop('created_at').endswith(('+01:00', '+02:00'))
    assert body == {'content_type': content_type, 'content_id': texts[content_type], 'refuge_id': str(world[0].pk),
                    'reason': 'hate_speech', 'details': 'Mira això', 'status': 'pending', 'priority': 'normal'}
    assert exists(content_type, texts[content_type]) and notice_rows() == []         # ni s'oculta ni s'avisa
    [entry] = audit_rows('text.report')
    assert (entry['actor_uid'], entry['target_type'], entry['target_id'], entry['legal_hold']) == (
        'u2', content_type, texts[content_type], False)


@override_settings(RATE_LIMIT_ENABLED=False)          # més denúncies seguides de les que el límit permet
def test_tots_els_motius_i_la_prioritat(client, world):
    high = {'child_sexual_abuse', 'child_endangerment', 'sexual_nonconsensual', 'terrorism_extremism', 'my_image'}
    for reason in REASONS:
        response = report(client, 'doubt', make_doubt(world[0], 'u1'), reason=reason, details='detall')
        assert response.json()['priority'] == ('high' if reason in high else 'normal'), reason


@pytest.mark.parametrize('body, field', [
    ({'content_type': 'media'}, 'content_type'), ({'content_type': 'refuge'}, 'content_type'),
    ({'content_type': None}, 'content_type'), ({'content_id': ''}, 'content_id'), ({'content_id': None}, 'content_id'),
    ({'reason': 'no_m_agrada'}, 'reason'), ({'reason': 'other'}, 'details'),
    ({'reason': 'other', 'details': '  '}, 'details'), ({'details': 'x' * 1001}, 'details'),
])
def test_dades_invalides(client, texts, body, field):
    response = api_post(client, TEXT_REPORTS, user_claims('u2'),
                        {'content_type': 'doubt', 'content_id': texts['doubt'], 'reason': 'hate_speech', **body})
    assert response.status_code == 400 and field in response.json()['details']
    assert count_reports() == 0


@pytest.mark.parametrize('content_type', TYPES)
def test_un_text_que_no_existeix(client, texts, content_type):
    other = texts['doubt' if content_type != 'doubt' else 'answer']                    # un ID d'un altre tipus
    for content_id in (ZERO_UUID, 'no-uuid', other):
        response = report(client, content_type, content_id)
        assert (response.status_code, response.json()['code'], response.json()['error']) == (
            404, 'not_found', 'not_found')


@pytest.mark.parametrize('content_type', TYPES)
def test_el_propi_text_no_i_dues_vegades_tampoc(client, texts, content_type):
    own = report(client, content_type, texts[content_type], uid='u1')
    assert (own.status_code, own.json()['code']) == (403, 'own_content')
    reported(client, content_type, texts[content_type])
    again = report(client, content_type, texts[content_type], reason='fraud_scam_spam')
    assert (again.status_code, again.json()['code']) == (409, 'already_reported')
    reported(client, content_type, texts[content_type], uid='u3')
    assert count_reports() == 2


def test_permisos(client, texts):
    body = {'content_type': 'doubt', 'content_id': texts['doubt'], 'reason': 'hate_speech'}
    make_user('nou', age_confirmed_at=None, age_threshold=None)
    make_user('blocat', is_blocked=True, blocked_reason='strikes', blocked_at='2026-01-01T00:00:00Z')
    assert api_post(client, TEXT_REPORTS, None, body).status_code == 401
    for uid, code in (('nou', 'age_not_confirmed'), ('blocat', 'user_blocked')):
        response = api_post(client, TEXT_REPORTS, user_claims(uid), body)
        assert (response.status_code, response.json()['code']) == (403, code)
    report_id = reported(client, 'doubt', texts['doubt'])
    assert api_get(client, ADMIN_TEXT_REPORTS, user_claims('u2')).status_code == 403
    assert resolve(client, report_id, claims=user_claims('u2')).status_code == 403


# =================================== cua d'admin ===================================

def test_la_cua_porta_el_text_el_refugi_i_l_ordre(client, world, texts):
    normal = reported(client, 'answer', texts['answer'])
    high = reported(client, 'experience', texts['experience'], uid='u3', reason='my_image', details='Soc jo')
    make_report(world[0], media_key_for(world[0]), 'u2', creator='u1')                 # les de mitjans no hi surten
    rows = queue(client)
    assert [row['id'] for row in rows] == [high, normal]
    assert set(rows[0]) == REPORT_KEYS | {'refuge_name', 'current_text'}
    first = rows[0]
    assert (first['content_type'], first['content_id'], first['text'], first['current_text']) == (
        'experience', texts['experience'], 'Text de experience', 'Text de experience')
    assert (first['refuge_id'], first['refuge_name']) == (str(world[0].pk), 'Refugi A')
    assert (first['reporter_uid'], first['content_creator_uid'], first['details']) == ('u3', 'u1', 'Soc jo')
    assert queue(client, 'resolved') == []
    media = api_get(client, ADMIN_REPORTS, admin_claims('adm')).json()
    assert media['count'] == 1 and media['reports'][0]['media_key'] == media_key_for(world[0])


def test_si_l_autor_l_edita_o_l_esborra_es_conserva_el_denunciat(client, texts):
    reported(client, 'experience', texts['experience'])
    url = f"/api/experiences/{texts['experience']}/"
    assert api_patch(client, url, user_claims('u1'), {'comment': 'Aquí no ha passat res'}).status_code == 200
    [row] = queue(client)
    assert (row['text'], row['current_text']) == ('Text de experience', 'Aquí no ha passat res')
    assert api_delete(client, url, user_claims('u1')).status_code == 200
    [row] = queue(client)
    assert (row['text'], row['current_text']) == ('Text de experience', None)
    data = resolve(client, row['id'], 'remove_and_strike').json()                      # encara es pot sancionar
    assert (data['content_removed'], data['strikes'], data['report']['removed_text']) == (False, 1, None)


def test_un_text_descartat_nomes_es_torna_a_denunciar_si_canvia(client, texts):
    resolve(client, reported(client, 'experience', texts['experience']), 'dismiss')
    assert report(client, 'experience', texts['experience']).json()['code'] == 'already_reported'
    url = f"/api/experiences/{texts['experience']}/"
    assert api_patch(client, url, user_claims('u1'), {'comment': 'Ara sí que insulto'}).status_code == 200
    second = reported(client, 'experience', texts['experience'])
    assert report(client, 'experience', texts['experience']).status_code == 409
    assert api_patch(client, url, user_claims('u1'), {'comment': 'I encara pitjor'}).status_code == 200
    assert report(client, 'experience', texts['experience']).status_code == 409         # la d'abans encara és pendent
    assert resolve(client, second).status_code == 200
    first, last = sorted(queue(client, 'resolved'), key=lambda row: row['created_at'])
    assert (first['text'], first['removed_text']) == ('Text de experience', None)
    assert (last['text'], last['removed_text'], last['current_text']) == ('Ara sí que insulto', 'I encara pitjor', None)


def test_la_cua_fa_una_sola_consulta(client, world, selectors):
    for i in range(4):
        reported(client, 'doubt', make_doubt(world[0], 'u1', f'Dubte {i}'))
    with system_context(), QueryCounter() as counter:
        assert len(selectors.list_text_reports('pending')) == 4
    assert counter.count == 1


# =================================== resoldre ===================================

@pytest.mark.parametrize('content_type', TYPES)
def test_retirar_esborra_el_text_i_avisa_l_autor(client, world, texts, content_type):
    first = reported(client, content_type, texts[content_type])
    second = reported(client, content_type, texts[content_type], uid='u3', reason='harassment_bullying')
    response = resolve(client, second)
    assert response.status_code == 200, response.content
    data = response.json()
    assert set(data) == {'report', 'resolved_report_ids', 'content_removed', 'strikes', 'user_blocked'}
    assert (data['content_removed'], data['strikes'], data['user_blocked']) == (True, None, False)
    assert sorted(data['resolved_report_ids']) == sorted([first, second])
    assert set(data['report']) == REPORT_KEYS and data['report']['text'] == f'Text de {content_type}'
    assert (data['report']['status'], data['report']['resolved_by']) == ('resolved', 'adm')
    assert not exists(content_type, texts[content_type])
    assert [exists(t, i) for t, i in texts.items() if t != content_type] == [True, True]

    [notice] = api_get(client, notices_url('u1'), user_claims('u1')).json()['notices']
    assert set(notice) == NOTICE_KEYS
    assert (notice['type'], notice['content_type'], notice['content_id'], notice['media_key']) == (
        'content_removed', content_type, texts[content_type], None)
    assert (notice['statement'], notice['refuge_id'], notice['reason']) == (
        STATEMENT, str(world[0].pk), 'harassment_bullying')
    again = resolve(client, first)
    assert (again.status_code, again.json()['code']) == (409, 'already_resolved')


def test_descartar_no_canvia_res_ni_avisa(client, texts):
    report_id = reported(client, 'doubt', texts['doubt'])
    data = resolve(client, report_id, 'dismiss').json()
    assert (data['content_removed'], data['strikes'], data['user_blocked']) == (False, None, False)
    assert exists('doubt', texts['doubt']) and notice_rows() == [] and queue(client) == []


def test_els_strikes_son_els_mateixos_que_els_dels_mitjans(client, world, texts):
    key = media_key_for(world[0])
    make_media(world[0], 'u1', key=key)
    media_report = make_report(world[0], key, 'u2', creator='u1')
    response = api_patch(client, resolve_url(media_report), admin_claims('adm'),
                         {'action': 'remove_and_strike', 'statement': STATEMENT})
    assert response.json()['strikes'] == 1
    second = resolve(client, reported(client, 'doubt', texts['doubt']), 'remove_and_strike').json()
    assert (second['strikes'], second['user_blocked']) == (2, False)
    third = resolve(client, reported(client, 'answer', texts['answer']), 'remove_and_strike').json()
    assert (third['strikes'], third['user_blocked']) == (3, True)
    assert user_state('u1')['blocked_reason'] == 'strikes'
    notices = api_get(client, notices_url('u1'), user_claims('u1')).json()['notices']
    assert sorted((n['type'], n['content_type']) for n in notices) == [
        ('account_blocked', 'answer'), ('strike', 'answer'), ('strike', 'doubt'), ('strike', 'media')]


def test_cada_cua_nomes_resol_les_seves(client, world, texts):
    text_report = reported(client, 'doubt', texts['doubt'])
    media_report = make_report(world[0], media_key_for(world[0]), 'u2', creator='u1')
    body = {'action': 'remove', 'statement': STATEMENT}
    assert api_patch(client, resolve_url(text_report), admin_claims('adm'), body).status_code == 404
    for report_id in (media_report, ZERO_UUID, 'no-uuid'):
        assert resolve(client, report_id).json() == {'error': 'Report not found'}
    assert resolve(client, text_report, 'ban').status_code == 400
    assert exists('doubt', texts['doubt'])


def test_retirar_un_dubte_o_una_resposta_s_emporta_les_que_en_pengen(client, world):
    doubt = make_doubt(world[0], 'u1')
    answer = make_answer(doubt, 'u2')
    reply = make_answer(doubt, 'u3', parent=answer)
    pending = reported(client, 'answer', reply, uid='u4')
    resolve(client, reported(client, 'answer', answer, uid='u1'))
    assert (exists('doubt', doubt), exists('answer', answer), exists('answer', reply)) == (True, False, False)
    [row] = queue(client)                                       # la de la rèplica continua pendent, amb el seu text
    assert (row['id'], row['current_text']) == (pending, None)
    resolve(client, reported(client, 'doubt', doubt))
    assert not exists('doubt', doubt)


# =================================== experiències amb fotos, CSAM ===================================

@pytest.fixture
def illustrated(world, texts, r2store):
    """L'experiència de `u1` amb dues fotos, i els seus fitxers (també les miniatures) a l'R2 fals."""
    keys = [media_key_for(world[0], name) for name in ('a', 'b')]
    for key in keys:
        make_exp_media(world[0], 'u1', texts['experience'], key=key, thumb_key=thumb(key))
        r2store.store[key] = r2store.store[thumb(key)] = b'imatge'
    return texts['experience'], keys


def thumb(key):
    return key.replace('.webp', '_thumb.webp')


def held(*keys):
    return {f'moderation-hold/{file}' for key in keys for file in (key, thumb(key))}


def test_retirar_una_experiencia_n_esborra_les_fotos(client, illustrated, r2store):
    experience, _ = illustrated
    assert resolve(client, reported(client, 'experience', experience)).json()['content_removed'] is True
    assert r2store.store == {} and not exists('experience', experience)
    assert sql('SELECT count(*) FROM refuges.refuge_media') == [(0,)]


def test_una_foto_amb_una_denuncia_csam_pendent_es_revisa_abans(client, world, illustrated, r2store):
    experience, (first, second) = illustrated
    photo = make_report(world[0], first, 'u3', CSAM, creator='u1')
    text = reported(client, 'experience', experience)
    response = resolve(client, text)
    assert (response.status_code, response.json()['code']) == (409, 'media_review_pending')
    assert exists('experience', experience) and notice_rows() == []
    assert set(r2store.store) == {first, second, thumb(first), thumb(second)}
    assert api_patch(client, resolve_url(photo), admin_claims('adm'),
                     {'action': 'remove', 'statement': STATEMENT}).status_code == 200
    assert resolve(client, text).status_code == 200
    assert set(r2store.store) == held(first)


def test_descartar_no_espera_la_revisio_de_les_fotos(client, world, illustrated):
    make_report(world[0], illustrated[1][0], 'u3', CSAM, creator='u1')
    assert resolve(client, reported(client, 'experience', illustrated[0]), 'dismiss').status_code == 200


@pytest.mark.real_audit_log
def test_un_text_csam_bloqueja_l_autor_i_es_conserva(client, illustrated, r2store):
    experience, keys = illustrated
    csam = reported(client, 'experience', experience, reason=CSAM)
    sibling = reported(client, 'experience', experience, uid='u3')
    data = resolve(client, sibling).json()
    assert (data['user_blocked'], data['strikes']) == (True, None)
    assert user_state('u1')['blocked_reason'] == 'csam_confirmed'
    assert set(r2store.store) == held(*keys)
    assert sql('SELECT bool_and(legal_hold) FROM moderation.media_reports WHERE id IN (%s, %s)',
               [csam, sibling]) == [(True,)]
    assert audit_rows('moderation.resolve')[0]['legal_hold'] is True


def test_si_r2_falla_no_canvia_res(client, illustrated, r2store):
    experience, _ = illustrated
    report_id = reported(client, 'experience', experience, reason=CSAM)
    down = EndpointConnectionError(endpoint_url='https://r2.test')
    r2store.client.copy_object.side_effect = r2store.client.head_object.side_effect = down
    response = resolve(client, report_id)
    assert response.status_code == 500 and set(response.json()) == {'error', 'error_id'}
    assert "l'evidència" in response.json()['error']
    assert exists('experience', experience) and len(queue(client)) == 1
    assert user_state('u1')['is_blocked'] is False and notice_rows() == []


def test_es_pot_reintentar_si_r2_nomes_va_esborrar_una_part(client, illustrated, r2store):
    """El primer intent va copiar l'evidència i esborrar un original, i després es va desfer."""
    experience, keys = illustrated
    report_id = reported(client, 'experience', experience, reason=CSAM)
    r2store.store[f'moderation-hold/{keys[0]}'] = r2store.store.pop(keys[0])
    assert resolve(client, report_id).status_code == 200
    assert set(r2store.store) == held(*keys)


# =================================== esborrats i restriccions ===================================

def _delete_user(uid):
    with system_context(), connection.cursor() as cur:
        cur.execute('DELETE FROM users.users WHERE uid = %s', [uid])
        cur.execute('SET CONSTRAINTS ALL IMMEDIATE')


def test_esborrar_l_autor_n_esborra_els_textos_denunciats(client, texts):
    reported(client, 'doubt', texts['doubt'])
    resolve(client, reported(client, 'answer', texts['answer']))
    kept = reported(client, 'experience', texts['experience'], reason=CSAM)
    _delete_user('u1')
    rows = sql('SELECT id::text, content_text, media_creator_uid FROM moderation.media_reports')
    assert rows == [(kept, 'Text de experience', None)]


@pytest.mark.parametrize('dismissed_first', [True, False])
def test_d_una_denuncia_csam_descartada_no_en_queda_el_text(client, texts, dismissed_first):
    kept = reported(client, 'doubt', texts['doubt'], reason=CSAM)
    steps = [lambda: resolve(client, kept, 'dismiss'), lambda: _delete_user('u1')]
    for step in steps if dismissed_first else reversed(steps):
        step()
    [row] = queue(client, 'resolved')
    assert (row['id'], row['text'], row['content_creator_uid']) == (kept, '', None)


def test_esborrar_el_denunciant_o_el_refugi(client, world, texts):
    reported(client, 'doubt', texts['doubt'])
    kept = reported(client, 'answer', texts['answer'], reason=CSAM)
    _delete_user('u2')
    [row] = queue(client)
    assert (row['id'], row['reporter_uid']) == (kept, 'unknown')
    with system_context():
        sql('DELETE FROM refuges.refuges WHERE id = %s RETURNING id', [world[0].pk])
        with connection.cursor() as cur:
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
    [row] = queue(client)
    assert (row['refuge_id'], row['refuge_name'], row['text']) == (None, None, 'Text de answer')


@pytest.mark.parametrize('columns, values', [
    ('content_type', "'doubt'"), ('content_type, content_id', "'doubt', uuidv7()"),
    ('content_type, media_key', "'doubt', 'k'"), ('content_type, content_id, content_text', "'media', uuidv7(), 'x'"),
    ('media_key, content_id', "'k', uuidv7()"), ('media_key, removed_text', "'k', 'x'"),
    ('content_type, content_id, content_text', "'refuge', uuidv7(), 'x'"),
])
def test_el_check_no_deixa_barrejar_mitjans_i_textos(world, columns, values):
    with pytest.raises(IntegrityError, match='media_reports_content_ck'), transaction.atomic():
        sql(f'INSERT INTO moderation.media_reports (refuge_id, reporter_uid, reason, {columns}) '
            f"VALUES (%s, 'u2', 'hate_speech', {values}) RETURNING id", [world[0].pk])
