import re
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.db import connection
from firebase_admin import messaging

from apps.accounts.models import UserAccount
from apps.accounts.tests.helpers import api_get, api_patch, sql, url, user_claims
from apps.core.rls import rls_context, system_context
from apps.core.timezone_utils import get_madrid_today
from apps.doubts import services as doubts
from apps.doubts.tests.helpers import make_doubt, make_user
from apps.moderation import services as moderation
from apps.moderation.models import MediaReport
from apps.notifications import services
from apps.notifications.messages import SOMEONE, TEXTS, Event, format_dates, render
from apps.notifications.models import Kind, NotificationMute, PushDevice
from apps.proposals import services as proposals
from apps.refuges.tests.helpers import make_media, make_refuge
from apps.renovations import services as renovations
from apps.visits import services as visits

pytestmark = [pytest.mark.django_db, pytest.mark.db_infra]

LINK = 'https://chat.whatsapp.com/abc'
SENT = messaging.SendResponse({'name': 'm'}, None)


def day(offset):
    return get_madrid_today() + timedelta(days=offset)


@pytest.fixture
def people():
    for uid in ('u1', 'u2', 'u3', 'adm'):
        make_user(uid, f'Nom {uid}', language_id='ca')
        services.register_device(uid, f'token-{uid}')
    return make_refuge(name='Refugi A')


@pytest.fixture
def push(push_queue, django_capture_on_commit_callbacks):
    """`push(uid, acció)` fa l'acció com a `uid`; retorna `[(token, títol, cos, path)]` dels avisos que surten."""
    def run(uid, action, admin=False):
        push_queue.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            with rls_context(uid, is_admin=admin):
                run.result = action()
        with patch.object(messaging, 'send_each') as send:
            send.side_effect = lambda batch: SimpleNamespace(responses=[SENT] * len(batch))
            for call in push_queue.call_args_list:
                services.deliver(*call.args[1:], **call.kwargs)
        return sorted((m.token, m.notification.title, m.notification.body, m.data['path'])
                      for call in send.call_args_list for m in call.args[0])
    return run


def visit(uid, refuge, on):
    with rls_context(uid):
        visits.create_visit(uid, refuge.pk, on, 1)


def create(refuge, start=10, end=12):
    return renovations.create_renovation('u1', refuge_id=refuge.pk, ini_date=day(start), fin_date=day(end),
                                         description='Teulada', group_link=LINK)


def test_una_reforma_nova_avisa_qui_te_una_visita_aquells_dies(people, push):
    visit('u2', people, day(12))
    visit('u3', people, day(13))
    visit('u1', people, day(10))
    sent = push('u1', lambda: create(people))
    assert sent == [('token-u2', 'Hi haurà una reforma quan hi vas',
                     f'Refugi A: {format_dates(day(10), day(12))}', f'reforma/{push.result.pk}')]


def test_canviar_les_dates_avisa_els_apuntats_i_les_visites_que_hi_cauen_de_nou(people, push):
    push('u1', lambda: create(people))
    pk = push.result.pk
    assert push('u2', lambda: renovations.add_participant(pk, 'u2')) == [
        ('token-u1', "Nom u2 s'ha apuntat a la teva reforma", f'Refugi A: {format_dates(day(10), day(12))}',
         f'reforma/{pk}')]
    visit('u2', people, day(15))
    visit('u3', people, day(15))
    sent = push('u1', lambda: renovations.update_renovation(pk, 'u1', fin_date=day(15)))
    assert [(token, title) for token, title, _, _ in sent] == [
        ('token-u2', 'Han canviat les dates de la reforma'), ('token-u3', 'Hi haurà una reforma quan hi vas')]


def test_editar_una_reforma_sense_canviar_dates_no_avisa(people, push):
    push('u1', lambda: create(people))
    pk = push.result.pk
    push('u2', lambda: renovations.add_participant(pk, 'u2'))
    assert push('u1', lambda: renovations.update_renovation(pk, 'u1', description='Porta', fin_date=day(12))) == []


@pytest.mark.parametrize('cancel', [
    lambda pk: renovations.delete_renovation(pk, 'u1'), lambda pk: renovations.delete_current_by_creator('u1')])
def test_anullar_una_reforma_avisa_els_apuntats(people, push, cancel):
    push('u1', lambda: create(people))
    pk = push.result.pk
    push('u2', lambda: renovations.add_participant(pk, 'u2'))
    assert push('u1', lambda: cancel(pk)) == [
        ('token-u2', "S'ha anul·lat la reforma", f'Refugi A: {format_dates(day(10), day(12))}', 'reformes')]


def test_una_reforma_passada_no_avisa(people, push):
    sql('INSERT INTO activity.visit_participants (refuge_id, visit_date, user_uid, num_visitors) VALUES (%s, %s, %s, 1)',
        [people.pk, day(-3), 'u2'])
    assert push('u1', lambda: create(people, -5, -2)) == []
    pk = push.result.pk
    sql('INSERT INTO activity.renovation_participants (renovation_id, user_uid) VALUES (%s, %s)', [pk, 'u3'])
    assert push('u1', lambda: renovations.delete_renovation(pk, 'u1')) == []


def test_una_resposta_avisa_qui_pregunta_pero_no_si_es_ell_mateix(people, push):
    doubt = make_doubt(people, 'u1')
    assert push('u1', lambda: doubts.create_answer(doubt_id=doubt, creator_uid='u1', message='Jo')) == []
    assert push('u2', lambda: doubts.create_answer(doubt_id=doubt, creator_uid='u2', message='Secret')) == [
        ('token-u1', 'Han respost el teu dubte', 'Refugi A', f'refugi/{people.pk}?section=doubts')]


def propose(uid, action='update', refuge=None, payload=None):
    with rls_context(uid):
        return proposals.create_proposal(creator_uid=uid, action=action, refuge_id=refuge.pk, payload=payload)


def test_revisar_una_proposta_avisa_l_autor(people, push):
    first, second = (propose(uid, refuge=people, payload={'altitude': 2000}) for uid in ('u1', 'u2'))
    assert push('adm', lambda: proposals.approve_proposal(proposal_id=first.pk, reviewer_uid='adm'), admin=True) == [
        ('token-u1', "S'ha aprovat la teva proposta", 'Refugi A', f'proposta/{first.pk}')]
    assert push('adm', lambda: proposals.reject_proposal(proposal_id=second.pk, reviewer_uid='adm'), admin=True) == [
        ('token-u2', "S'ha rebutjat la teva proposta", 'Refugi A', f'proposta/{second.pk}')]


def test_una_proposta_feta_sense_connexio_avisa_l_autor_perque_la_revisi(people, push):
    payload = {'name': 'Cabana Nova', 'coord': {'lat': 41.0, 'long': 1.0}}
    with patch('apps.proposals.services.elevation.get_elevation', return_value=1855):
        sent = push('u1', lambda: proposals.create_proposal(
            creator_uid='u1', action='create', payload=payload, complete_missing=True))
    assert sent == [('token-u1', "S'ha pujat la teva proposta: revisa-la",
                     "Cabana Nova: comprova'n el municipi, la regió i l'altitud", f'proposta/{push.result.pk}')]


def test_eliminar_un_refugi_avisa_tambe_els_autors_de_les_altres_propostes(people, push):
    delete = propose('u1', 'delete', people)
    other = propose('u2', refuge=people, payload={'altitude': 2000})
    sent = push('adm', lambda: proposals.approve_proposal(proposal_id=delete.pk, reviewer_uid='adm'), admin=True)
    assert [(token, path) for token, _, _, path in sent] == [
        ('token-u1', f'proposta/{delete.pk}'), ('token-u2', f'proposta/{other.pk}')]


@pytest.mark.parametrize('action, expected', [
    ('remove', [('token-u1', 'Hem retirat un contingut teu', "Toca per veure'n el motiu", 'avisos')]), ('dismiss', [])])
def test_retirar_un_contingut_avisa_l_autor(people, push, action, expected):
    media = make_media(people, 'u1')
    push('u2', lambda: moderation.create_report(reporter_uid='u2', refuge_id=people.pk, media_key=media.key,
                                                reason='other', details='x'))
    with system_context():
        report = MediaReport.objects.get()
    assert push('adm', lambda: moderation.resolve_report(
        report_id=report.pk, action=action, statement='Motiu', admin_uid='adm'), admin=True) == expected


def test_si_l_accio_es_desfa_no_s_avisa(people, push_queue, django_capture_on_commit_callbacks):
    doubt = make_doubt(people, 'u1')
    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(RuntimeError), rls_context('u2'):
            doubts.create_answer(doubt_id=doubt, creator_uid='u2', message='Sí')
            raise RuntimeError
    push_queue.assert_not_called()


def test_no_s_envia_un_tipus_apagat_i_els_altres_si(people, push):
    doubt = make_doubt(people, 'u1')
    with rls_context('u1'):
        services.update_settings('u1', {Kind.DOUBT_ANSWERS: False})
    assert push('u2', lambda: doubts.create_answer(doubt_id=doubt, creator_uid='u2', message='Sí')) == []
    with rls_context('u1'):
        services.update_settings('u1', {Kind.DOUBT_ANSWERS: True, Kind.PROPOSALS: False})
    assert len(push('u2', lambda: doubts.create_answer(doubt_id=doubt, creator_uid='u2', message='Sí'))) == 1


def test_els_tokens_caducats_s_esborren(people):
    services.register_device('u1', 'token-vell')
    responses = {'token-u1': SENT,
                 'token-vell': messaging.SendResponse(None, messaging.UnregisteredError('Not found'))}
    with patch.object(messaging, 'send_each') as send:
        send.side_effect = lambda batch: SimpleNamespace(responses=[responses[m.token] for m in batch])
        services.deliver(Event.CONTENT_REMOVED, ['u1'], 'avisos')
    with system_context():
        assert list(PushDevice.objects.filter(user_id='u1').values_list('token', flat=True)) == ['token-u1']


def test_un_error_de_firebase_no_surt_del_segon_pla(people):
    with patch.object(services, 'deliver', side_effect=RuntimeError), patch.object(services.connections, 'close_all'):
        services._deliver_in_background(Event.CONTENT_REMOVED, ['u1'], 'avisos')


def put_device(client, uid, body, claims_uid=None):
    from apps.accounts.tests.helpers import _send
    return _send('put', client, url(uid, 'push-devices'), user_claims(claims_uid or uid), body, {})


def test_desar_un_mobil_el_passa_al_compte_que_hi_entra(people, client):
    assert put_device(client, 'u2', {'token': 'token-u1'}).status_code == 204
    assert put_device(client, 'u2', {'token': 'token-u1'}).status_code == 204
    with system_context():
        assert PushDevice.objects.get(pk='token-u1').user_id == 'u2'


@pytest.mark.parametrize('body', [{}, {'token': ''}, {'token': 'amb espai'}, {'token': 'x' * 4097}])
def test_token_no_valid(people, client, body):
    assert put_device(client, 'u1', body).status_code == 400


def test_nomes_es_poden_tocar_els_avisos_propis(people, client):
    assert put_device(client, 'u1', {'token': 't'}, 'u2').status_code == 403
    assert api_get(client, url('u1', 'notification-settings'), user_claims('u2')).status_code == 403
    assert api_patch(client, url('u1', 'notification-settings'), user_claims('u2'), {}).status_code == 403


def test_es_guarden_com_a_molt_deu_mobils(people):
    for n in range(12):
        services.register_device('u1', f'mobil-{n}')
    with system_context():
        assert PushDevice.objects.filter(user_id='u1').count() == services.MAX_DEVICES_PER_USER


def test_els_interruptors_nomes_canvien_el_que_s_envia(people, client):
    path = url('u1', 'notification-settings')
    everything = dict.fromkeys(Kind.values, True)
    assert api_get(client, path, user_claims('u1')).json() == everything
    for _ in range(2):
        response = api_patch(client, path, user_claims('u1'), {'proposals': False})
        assert response.json() == {**everything, 'proposals': False}
    assert api_patch(client, path, user_claims('u1'), {'moderation': False}).json() == {
        **everything, 'proposals': False, 'moderation': False}
    assert api_patch(client, path, user_claims('u1'), {'proposals': 'potser'}).status_code == 400


def test_rls_els_tokens_nomes_els_veu_el_sistema_i_els_silencis_son_privats(people):
    with rls_context('u1'):
        services.update_settings('u1', {Kind.PROPOSALS: False})
        assert not PushDevice.objects.exists()
        assert NotificationMute.objects.count() == 1
    with rls_context('adm', is_admin=True):
        assert not PushDevice.objects.exists() and not NotificationMute.objects.exists()


def test_esborrar_el_compte_n_esborra_els_mobils(people):
    with rls_context('u1'):
        services.update_settings('u1', {Kind.PROPOSALS: False})
        UserAccount.objects.filter(pk='u1').delete()
    with system_context():
        assert not PushDevice.objects.filter(user_id='u1').exists() and not NotificationMute.objects.exists()


def test_hi_ha_text_en_tots_els_idiomes():
    with connection.cursor() as cur:
        cur.execute('SELECT code FROM users.languages')
        languages = {code for code, in cur.fetchall()}
    assert set(SOMEONE) == languages and set(TEXTS) == set(Event)
    for event, texts in TEXTS.items():
        assert set(texts) == languages, event
        fields = {language: set(re.findall(r'{(\w+)}', ' '.join(text))) for language, text in texts.items()}
        assert len({frozenset(found) for found in fields.values()}) == 1, event
    assert render(Event.RENOVATION_JOINED, 'ca')[0].startswith('Algú ')
    assert render(Event.DOUBT_ANSWERED, 'xx')[0] == TEXTS[Event.DOUBT_ANSWERED]['en'][0]


def test_un_mobil_que_fa_mes_de_270_dies_que_no_es_connecta_s_oblida(people):
    sql("UPDATE users.push_devices SET seen_at = now() - interval '271 days' WHERE user_uid = 'u2'")
    sql("UPDATE users.push_devices SET seen_at = now() - interval '269 days' WHERE user_uid = 'u3'")
    services.register_device('u1', 'token-u1')
    assert sql("SELECT user_uid FROM users.push_devices WHERE user_uid <> 'adm' ORDER BY 1") == [('u1',), ('u3',)]
