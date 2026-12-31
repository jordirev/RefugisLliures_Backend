from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from firebase_admin import messaging

from apps.core.rls import rls_context, system_context
from apps.notifications import services as notifications
from apps.notifications.models import Kind
from apps.renovations import selectors, services
from apps.renovations.models import Renovation
from apps.renovations.tests.helpers import (
    FINISHED, PROFILE_REQUIRED, RENOVATIONS, api_get, api_patch, api_post, day, make_renovation, make_user, missing_uuid,
    new_body, participants_of, refuge_reno_url, reno_url, renovation_row, sql, user_claims)

pytestmark = [pytest.mark.django_db, pytest.mark.db_infra, pytest.mark.integration, pytest.mark.real_permissions]

SENT = messaging.SendResponse({'name': 'm'}, None)


def finish(client, rid, uid='u1', **kwargs):
    return api_post(client, reno_url(rid, 'finish'), user_claims(uid), {}, **kwargs)


def finished_at(rid):
    return sql('SELECT finished_at FROM activity.renovations WHERE id = %s', [rid])[0][0]


def ids(response):
    assert response.status_code == 200, response.content
    return [item['id'] for item in response.json()]


@pytest.fixture
def sent():
    """Títol, destinatari i pantalla de cada avís que surt cap a Firebase."""
    out = []

    def send(batch):
        out.extend((m.token, m.notification.title, m.notification.body, m.data) for m in batch)
        return SimpleNamespace(responses=[SENT] * len(batch))
    with patch.object(messaging, 'send_each', side_effect=send):
        yield out


@pytest.fixture
def phones(world):
    for uid in ('u1', 'u2', 'u3', 'u4'):
        sql("UPDATE users.users SET language = 'ca' WHERE uid = %s", [uid])
        notifications.register_device(uid, f'token-{uid}')
    return world


@pytest.fixture
def delivered(push_queue, django_capture_on_commit_callbacks):
    def run(action):
        push_queue.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            result = action()
        for call in push_queue.call_args_list:
            notifications.deliver(*call.args[1:], **call.kwargs)
        return result
    return run


def test_l_organitzador_la_dona_per_acabada_abans_d_hora(client, world):
    rid = make_renovation(world.refuge, 'u1', ini=day(-2), fin=day(6), participants=['u2'])
    response = finish(client, rid)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body['fin_date'] == day(0).isoformat() and body['ini_date'] == day(-2).isoformat()
    assert body['finished_at'] and body['participants_uids'] == ['u2'] and body['group_link']
    rid = str(rid)
    assert rid not in ids(api_get(client, RENOVATIONS, user_claims('u1')))
    assert rid not in ids(api_get(client, f'{refuge_reno_url(world.refuge.pk)}?active_only=true', user_claims('u1')))
    assert rid in ids(api_get(client, refuge_reno_url(world.refuge.pk), user_claims('u1')))
    for uid in ('u1', 'u2'):
        assert ids(api_get(client, FINISHED, user_claims(uid))) == [rid]
    assert ids(api_get(client, FINISHED, user_claims('u3'))) == []


def test_una_reforma_oberta_no_te_data_de_tancament(client, world):
    rid = make_renovation(world.refuge, 'u1', ini=day(0), fin=day(0))
    assert api_get(client, reno_url(rid), user_claims('u1')).json()['finished_at'] is None


def test_acabar_la_deixa_lliure_a_partir_de_dema(client, world):
    rid = make_renovation(world.refuge, 'u1', ini=day(-2), fin=day(6))
    assert finish(client, rid).status_code == 200
    today, tomorrow = ({'ini_date': day(n).isoformat(), 'fin_date': day(3).isoformat()} for n in (0, 1))
    assert api_post(client, RENOVATIONS, user_claims('u2'), new_body(world.refuge, **today)).status_code == 409
    assert api_post(client, RENOVATIONS, user_claims('u2'), new_body(world.refuge, **tomorrow)).status_code == 201


def test_l_ultim_dia_tambe_es_pot_acabar(client, world):
    rid = make_renovation(world.refuge, 'u1', ini=day(0), fin=day(0))
    assert finish(client, rid).status_code == 200
    assert renovation_row(rid)['fin_date'] == day(0)


def test_una_que_no_ha_comencat_no_es_pot_acabar(client, world):
    rid = make_renovation(world.refuge, 'u1', ini=day(1), fin=day(6))
    response = finish(client, rid)
    assert response.status_code == 409 and response.json()['code'] == 'renovation_not_started'
    assert finished_at(rid) is None and renovation_row(rid)['fin_date'] == day(6)


@pytest.mark.parametrize('uid', ['u2', 'u3', 'adm'])
def test_nomes_l_acaba_qui_l_organitza(client, world, uid):
    rid = make_renovation(world.refuge, 'u1', ini=day(-2), fin=day(6), participants=['u2'])
    assert finish(client, rid, uid).status_code == 403
    assert finished_at(rid) is None


def test_reforma_inexistent_o_id_no_valid(client, world):
    for rid in (missing_uuid(), 'no-es-un-uuid'):
        assert finish(client, rid).status_code == 404


def test_cal_perfil_edat_i_no_estar_bloquejat(client, world):
    rid = make_renovation(world.refuge, 'u1', ini=day(-2), fin=day(6))
    assert finish(client, rid, 'sense-perfil', ensure=False).json()['code'] == PROFILE_REQUIRED
    sql("UPDATE users.users SET is_blocked = true, blocked_at = now(), blocked_reason = 'csam_confirmed' WHERE uid = 'u1'")
    assert finish(client, rid).status_code == 403
    assert finished_at(rid) is None


def test_un_error_de_la_bd_no_en_filtra_el_text(client, world):
    with patch.object(services, 'finish_renovation', side_effect=RuntimeError('host=secret')):
        response = finish(client, missing_uuid())
    assert response.status_code == 500 and 'secret' not in response.content.decode()


def test_acabar_avisa_un_cop_l_organitzador_i_els_participants(client, phones, delivered, sent):
    rid = make_renovation(phones.refuge, 'u1', ini=day(-2), fin=day(6), participants=['u2', 'u3'], expelled=['u4'])
    assert delivered(lambda: finish(client, rid)).status_code == 200
    assert sorted(token for token, *_ in sent) == ['token-u1', 'token-u2', 'token-u3']
    _, title, body, data = sent[0]
    assert title == 'La reforma ha acabat' and body.startswith('R1') and 'fotos' in body
    assert data == {'path': f'reforma/{rid}', 'kind': 'renovation_finished'}


def test_tocar_ho_dues_vegades_no_canvia_res_ni_torna_a_avisar(client, phones, delivered, sent):
    rid = make_renovation(phones.refuge, 'u1', ini=day(-2), fin=day(6))
    first = delivered(lambda: finish(client, rid)).json()
    second = delivered(lambda: finish(client, rid))
    assert second.status_code == 200 and second.json() == first
    assert len(sent) == 1


def test_acabada_a_ma_i_despres_passada_la_data_nomes_un_avis(client, phones, delivered, sent):
    rid = make_renovation(phones.refuge, 'u1', ini=day(-9), fin=day(6), participants=['u2'])
    delivered(lambda: finish(client, rid))
    sql('UPDATE activity.renovations SET fin_date = %s WHERE id = %s', [day(-1), rid])
    call_command('close_ended_renovations')
    assert len(sent) == 2


def test_quan_passa_la_data_el_job_la_tanca_i_avisa_un_sol_cop(phones, sent):
    ended = make_renovation(phones.refuge, 'u1', ini=day(-5), fin=day(-1), participants=['u2'])
    today = make_renovation(phones.refuge2, 'u3', ini=day(-5), fin=day(0))
    for _ in range(2):
        call_command('close_ended_renovations')
    assert sorted((token, data['path']) for token, _, _, data in sent) == [
        ('token-u1', f'reforma/{ended}'), ('token-u2', f'reforma/{ended}')]
    assert finished_at(ended) and finished_at(today) is None
    assert renovation_row(ended)['fin_date'] == day(-1)


def test_una_d_acabada_fa_dies_es_tanca_sense_avisar(phones, sent):
    old = make_renovation(phones.refuge, 'u1', ini=day(-30), fin=day(-8))
    recent = make_renovation(phones.refuge, 'u1', ini=day(-7), fin=day(-7))
    call_command('close_ended_renovations')
    assert [data['path'] for *_, data in sent] == [f'reforma/{recent}']
    assert finished_at(old)


def test_si_l_enviament_d_una_falla_les_altres_surten_i_aquella_es_reintenta(phones, sent):
    first = make_renovation(phones.refuge, 'u1', ini=day(-5), fin=day(-3))
    second = make_renovation(phones.refuge2, 'u2', ini=day(-5), fin=day(-1))
    deliver = notifications.deliver

    def broken(event, uids, path, **kwargs):
        if path.endswith(str(first)):
            raise RuntimeError('Firebase no respon')
        return deliver(event, uids, path, **kwargs)
    with patch.object(services, 'deliver', side_effect=broken), pytest.raises(CommandError):
        call_command('close_ended_renovations')
    assert finished_at(first) is None and finished_at(second)
    call_command('close_ended_renovations')
    assert [token for token, *_ in sent] == ['token-u2', 'token-u1']


def test_una_reforma_anonima_acabada_avisa_els_participants(phones, sent):
    make_renovation(phones.refuge, None, ini=day(-5), fin=day(-1), participants=['u2'])
    call_command('close_ended_renovations')
    assert [token for token, *_ in sent] == ['token-u2']


def test_qui_ha_apagat_aquest_avis_no_el_rep(phones, sent):
    with rls_context('u2'):
        notifications.update_settings('u2', {Kind.RENOVATION_FINISHED: False})
    make_renovation(phones.refuge, 'u1', ini=day(-5), fin=day(-1), participants=['u2'])
    call_command('close_ended_renovations')
    assert [token for token, *_ in sent] == ['token-u1']


@pytest.mark.parametrize('ended_by', ['hand', 'date'])
def test_les_dates_d_una_acabada_ja_no_canvien_pero_el_text_si(client, world, ended_by):
    fin = day(6) if ended_by == 'hand' else day(-1)
    rid = make_renovation(world.refuge, 'u1', ini=day(-5), fin=fin)
    if ended_by == 'hand':
        finish(client, rid)
    before = renovation_row(rid)
    response = api_patch(client, reno_url(rid), user_claims('u1'), {'fin_date': day(9).isoformat()})
    assert response.status_code == 409 and response.json()['code'] == 'renovation_finished'
    assert renovation_row(rid) == before
    assert api_patch(client, reno_url(rid), user_claims('u1'), {'description': 'Teulada'}).status_code == 200
    assert renovation_row(rid)['description'] == 'Teulada'


@pytest.mark.parametrize('uid', ['u2', 'u3'])
def test_que_es_va_fer_nomes_ho_escriu_qui_l_organitzava(client, world, uid):
    rid = make_renovation(world.refuge, 'u1', ini=day(-5), fin=day(-1), participants=['u2'])
    before = renovation_row(rid)
    assert api_patch(client, reno_url(rid), user_claims(uid), {'description': 'Hack'}).status_code == 403
    assert api_patch(client, reno_url(rid), user_claims('u1'), {'description': ' '}).status_code == 400
    assert renovation_row(rid) == before


def join(client, rid, uid):
    return api_post(client, reno_url(rid, 'participants'), user_claims(uid), {})


@pytest.mark.parametrize('ended_by', ['date', 'hand'])
def test_a_una_d_acabada_ja_no_s_hi_pot_apuntar_ningu(client, phones, delivered, sent, ended_by):
    fin = day(-1) if ended_by == 'date' else day(3)
    rid = make_renovation(phones.refuge, 'u1', ini=day(-2), fin=fin, link='https://t.me/+grup', participants=['u2'],
                          expelled=['u4'])
    if ended_by == 'hand':
        assert finish(client, rid).status_code == 200
    sent.clear()

    response = join(client, rid, 'u3')
    assert (response.status_code, response.json()['code']) == (409, 'renovation_finished')
    assert 't.me' not in response.content.decode()
    assert participants_of(rid) == ['u2']
    assert sent == []
    assert ids(api_get(client, FINISHED, user_claims('u3'))) == []
    assert (join(client, rid, 'u1').status_code, join(client, rid, 'u4').status_code) == (400, 403)
    assert 'code' not in join(client, rid, 'u2').json()


def test_l_ultim_dia_encara_s_hi_pot_apuntar(client, world):
    rid = make_renovation(world.refuge, 'u1', ini=day(-2), fin=day(0))
    assert join(client, rid, 'u3').status_code == 200
    assert participants_of(rid) == ['u3']


def test_qui_elimina_el_compte_conserva_la_reforma_acabada_avui_com_a_anonima(client, world):
    rid = make_renovation(world.refuge, 'u1', ini=day(-2), fin=day(6), participants=['u2'])
    finish(client, rid)
    with system_context():
        services.delete_current_by_creator('u1')
        services.clear_past_texts('u1')
    row = renovation_row(rid)
    assert row and row['description'] == services.ERASED_TEXT


def test_la_llista_d_acabades_no_barreja_les_que_encara_duren(client, world):
    make_renovation(world.refuge, 'u1', ini=day(-2), fin=day(0))
    ended = make_renovation(world.refuge2, 'u1', ini=day(-2), fin=day(-1))
    with rls_context('u1'):
        assert [r.pk for r in selectors.list_finished_renovations('u1')] == [ended]
        assert ended not in [r.pk for r in selectors.list_active_renovations()]


def test_un_tercer_no_la_pot_tancar_ni_per_sql(world):
    rid = make_renovation(world.refuge, 'u1', ini=day(-2), fin=day(6))
    with rls_context('u2'), connection.cursor() as cur:
        cur.execute('UPDATE activity.renovations SET finished_at = now() WHERE id = %s', [rid])
        assert cur.rowcount == 0
