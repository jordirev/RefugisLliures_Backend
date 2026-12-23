"""Seeds modulars contra Postgres real: cada app es carrega sola i el cleanup deixa la BD exactament com estava."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connections
from django.db.models.functions import Now

from apps.accounts.models import UserAccount
from apps.audit.models import AuditLog
from apps.core import seeding
from apps.moderation.models import MediaReport
from apps.refuges.models import Refuge

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db(databases=['default', 'migrator'])]

APPS = ['accounts', 'audit', 'core', 'doubts', 'experiences', 'moderation', 'proposals', 'refuges', 'renovations',
        'uploads', 'visits']


def _flush_constraints():
    """Les FK i `renovations_requires_link` són diferides: sense `COMMIT`, cal forçar-les perquè el test les vegi."""
    with connections['migrator'].cursor() as cur:
        cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
        cur.execute('SET CONSTRAINTS ALL DEFERRED')


@pytest.fixture
def before():
    """Una BD que ja té dades reals: un usuari i un refugi que cap seed pot tocar."""
    from django.contrib.gis.geos import Point
    UserAccount.objects.using('migrator').create(uid='usuari-real')
    Refuge.objects.using('migrator').create(name='Refugi real', coord=Point(1.5, 42.5, srid=4326))
    return seeding.fingerprint()


def test_totes_les_apps_amb_dades_tenen_seed():
    assert seeding.available() == APPS


@pytest.mark.parametrize('label', APPS)
def test_cada_app_es_carrega_sola_i_el_cleanup_ho_deixa_tot_igual(label, before):
    ordered, created = seeding.load([label])
    _flush_constraints()
    assert ordered[-1] == label
    changed = {t for t, value in seeding.fingerprint().items() if value != before[t]}
    assert changed == set(created)                 # `load` no escriu res que no hagi comptat
    seeding.cleanup()
    _flush_constraints()
    assert seeding.fingerprint() == before


def test_carregar_dues_vegades_dona_el_mateix_estat(before):
    seeding.load(APPS)
    _, created = seeding.load(APPS)
    _flush_constraints()
    counts = {t: rows for t, (rows, _) in seeding.fingerprint().items()}
    for table, rows in created.items():
        assert counts[table] == before[table][0] + rows


def test_netejar_una_app_no_toca_les_altres(before):
    seeding.load(['visits', 'doubts'])
    seeding.cleanup(['visits'])
    after = {t: rows for t, (rows, _) in seeding.fingerprint().items()}
    assert after['activity.visit_participants'] == before['activity.visit_participants'][0]
    assert after['activity.doubts'] > before['activity.doubts'][0]


def test_netejar_una_app_s_emporta_les_que_en_depenen(before):
    """`moderation` denuncia mitjans de `refuges`: treure només `refuges` les deixaria apuntant al no-res."""
    seeding.load(['moderation'])
    seeding.cleanup(['refuges'])
    after = seeding.fingerprint()
    assert after['moderation.media_reports'] == before['moderation.media_reports']
    assert after['refuges.refuge_media'] == before['refuges.refuge_media']


def test_el_cleanup_recull_el_que_han_creat_les_peticions(before):
    """Un refugi nascut d'una proposta aprovada i una denúncia CSAM que sobreviu a l'esborrat de l'usuari i del refugi."""
    from django.contrib.gis.geos import Point
    seeding.load(['core'])
    aprovat = Refuge.objects.using('migrator').create(
        name=seeding.seed_name('aprovat'), coord=Point(-40, 35, srid=4326))
    MediaReport.objects.using('migrator').create(
        media_key=f'refugis-lliures/{aprovat.pk}/y.webp', reason='child_sexual_abuse', legal_hold=True,
        source='automatic')
    MediaReport.objects.using('migrator').create(
        refuge_id=seeding.seed_id('llac'), media_key=f"refugis-lliures/{seeding.seed_id('llac')}/x.webp",
        reporter_id=seeding.seed_uid('biel'), reason='child_sexual_abuse', legal_hold=True)
    with connections['migrator'].cursor() as cur:
        cur.execute('DELETE FROM users.users WHERE uid = %s', [seeding.seed_uid('biel')])
        cur.execute('DELETE FROM refuges.refuges WHERE id = %s', [seeding.seed_id('llac')])
    _flush_constraints()
    assert MediaReport.objects.using('migrator').filter(reporter=None, refuge=None).exists()
    seeding.cleanup()
    assert seeding.fingerprint() == before


def test_el_cleanup_recull_l_auditoria_d_una_pujada_bloquejada(before):
    """Només hi surt l'id de la pujada: cap UID ni refugi. La relaciona amb l'usuari la clau de la seva denúncia."""
    seeding.load(['core'])
    upload_id = '01a29faf-6f0a-7b3e-985c-249d5d587ac0'
    MediaReport.objects.using('migrator').create(
        media_key=f'moderation-hold/{upload_id}', reason='child_sexual_abuse', legal_hold=True, source='automatic',
        media_creator_id=seeding.seed_uid('biel'))
    AuditLog.objects.using('migrator').create(
        action='moderation.hash_block', target_type='upload', target_id=upload_id, metadata={'upload_id': upload_id})
    seeding.cleanup()
    assert seeding.fingerprint() == before


def test_el_cleanup_recull_la_denuncia_d_un_text_sense_usuaris_ni_refugi(before):
    """La d'un text creat per l'API (ID sense marca) només es relaciona amb les seeds per l'auditoria."""
    report = MediaReport.objects.using('migrator').create(
        content_type='doubt', content_id='01a29faf-6f0a-7b3e-985c-249d5d587ac1', content_text='x', legal_hold=True,
        reason='child_sexual_abuse', anonymized_at=Now())
    AuditLog.objects.using('migrator').create(
        action='text.report', target_type='doubt', target_id=str(report.content_id), legal_hold=True,
        metadata={'refuge_id': str(seeding.seed_id('llac')), 'report_id': str(report.pk)})
    seeding.cleanup()
    assert seeding.fingerprint() == before


def test_les_comandes_informen_del_que_fan(before):
    out = StringIO()
    call_command('seed', 'doubts', stdout=out)
    assert 'BD: local' in out.getvalue() and 'activity.doubts: 2' in out.getvalue()
    out = StringIO()
    call_command('seed_cleanup', stdout=out)
    assert 'activity.doubts: 2' in out.getvalue()
    out = StringIO()
    call_command('seed_cleanup', stdout=out)
    assert '0 files esborrades' in out.getvalue()
