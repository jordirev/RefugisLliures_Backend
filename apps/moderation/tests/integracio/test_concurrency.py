"""
Concurrència de la moderació (chunk 9, revisió SQL):

- Dos admins resolen alhora la mateixa denúncia (o dues denúncies del mateix mitjà): **exactament un guanya** (l'altre rep
  `AlreadyResolved`), un sol strike i un sol avís.
- Tres denunciants diferents denuncien alhora un mitjà visible: el mitjà queda ocult i l'autor rep **un** sol avís
  (el recompte de denunciants i l'ocultació es serialitzen amb un bloqueig de la fila del mitjà).
- Resoldre bloqueja el mateix mitjà abans de llegir les denúncies: una denúncia en curs entra a la decisió.
- Els textos igual, i una foto i el text de la mateixa experiència es resolen alhora sense interbloqueig.

Cada fil té la seva connexió `app` (`rls_context` de l'usuari); les dades es comprometen de debò amb `migrator`
(fixture `commit_world`, que les esborra abans i després). Marcats `slow`.
"""
import threading
import time

import pytest
from django.db import connection, connections

from apps.core.rls import rls_context

pytestmark = [pytest.mark.db_infra, pytest.mark.integration, pytest.mark.slow, pytest.mark.real_permissions]

KEY = 'refugis-lliures/conc/m1.webp'


@pytest.fixture
def commit_world(migrator_db):
    def wipe():
        with migrator_db.cursor() as cur:
            cur.execute('DELETE FROM moderation.moderation_notices')
            cur.execute('DELETE FROM moderation.media_reports')
            cur.execute('DELETE FROM users.users')
            cur.execute('DELETE FROM refuges.refuges')

    class World:
        def __init__(self):
            with migrator_db.cursor() as cur:
                for uid in ('author', 'rep1', 'rep2', 'rep3', 'adm', 'adm2'):
                    cur.execute('INSERT INTO users.users (uid, age_confirmed_at, age_threshold) VALUES (%s, now(), 16)',
                                [uid])
                    cur.execute('INSERT INTO users.user_public_profiles (uid) VALUES (%s)', [uid])
                cur.execute("INSERT INTO refuges.refuges (name, coord, places) VALUES "
                            "('Conc', ST_GeogFromText('SRID=4326;POINT(1.5 42.5)'), 10) RETURNING id")
                self.refuge = str(cur.fetchone()[0])
                cur.execute('INSERT INTO refuges.refuge_amenities (refuge_id) VALUES (%s)', [self.refuge])
                cur.execute("INSERT INTO refuges.refuge_media (key, refuge_id, creator_uid, media_type, content_type, "
                            "status, rights_confirmed_at) VALUES (%s, %s, 'author', 'image', 'image/webp', %s, now())",
                            [KEY, self.refuge, 'hidden_pending_review'])

        def report(self, reporter, reason='hate_speech'):
            with migrator_db.cursor() as cur:
                cur.execute("INSERT INTO moderation.media_reports (refuge_id, media_key, reporter_uid, reason, "
                            "media_creator_uid) VALUES (%s, %s, %s, %s, 'author') RETURNING id",
                            [self.refuge, KEY, reporter, reason])
                return str(cur.fetchone()[0])

        def set_media_status(self, status):
            with migrator_db.cursor() as cur:
                cur.execute('UPDATE refuges.refuge_media SET status = %s WHERE key = %s', [status, KEY])

        def one(self, sql, params=()):
            with migrator_db.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchone()

    wipe()
    yield World()
    wipe()


def run_parallel(django_db_blocker, jobs):
    """Executa cada `job()` en un fil (barrera d'inici); retorna `[('ok', valor) | ('err', excepcio)]` en ordre."""
    barrier = threading.Barrier(len(jobs))
    results = [None] * len(jobs)

    def worker(i, job):
        try:
            barrier.wait(timeout=10)
            results[i] = ('ok', job())
        except Exception as exc:                                  # noqa: BLE001
            results[i] = ('err', exc)
        finally:
            connections.close_all()

    with django_db_blocker.unblock():
        threads = [threading.Thread(target=worker, args=(i, j)) for i, j in enumerate(jobs)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
    return results


def resolve_job(services, report_id, admin, action='remove_and_strike'):
    def job():
        with rls_context(uid=admin, is_admin=True):
            return services.resolve_report(report_id=report_id, action=action, statement='motiu', admin_uid=admin)
    return job


def create_job(services, world, reporter, reason='hate_speech'):
    def job():
        with rls_context(uid=reporter):
            return services.create_report(reporter_uid=reporter, refuge_id=world.refuge, media_key=KEY, reason=reason)
    return job


def test_dos_admins_resolen_la_mateixa_denuncia_nomes_un_guanya(commit_world, django_db_blocker, services):
    rid = commit_world.report('rep1')
    results = run_parallel(django_db_blocker, [resolve_job(services, rid, 'adm'), resolve_job(services, rid, 'adm2')])
    oks = [r for kind, r in results if kind == 'ok']
    errs = [r for kind, r in results if kind == 'err']
    assert len(oks) == 1 and len(errs) == 1 and isinstance(errs[0], services.AlreadyResolved), results
    assert commit_world.one('SELECT moderation_strikes FROM users.users WHERE uid = %s', ['author']) == (1,)
    assert commit_world.one('SELECT count(*) FROM moderation.moderation_notices') == (1,)
    status, resolved_by = commit_world.one('SELECT status, resolved_by FROM moderation.media_reports WHERE id = %s', [rid])
    assert status == 'resolved' and resolved_by in ('adm', 'adm2')


def test_dues_denuncies_germanes_resoltes_alhora_nomes_una_decisio(commit_world, django_db_blocker, services):
    a, b = commit_world.report('rep1'), commit_world.report('rep2')
    results = run_parallel(django_db_blocker, [resolve_job(services, a, 'adm'), resolve_job(services, b, 'adm2')])
    assert sorted(kind for kind, _ in results) == ['err', 'ok'], results
    assert commit_world.one('SELECT moderation_strikes FROM users.users WHERE uid = %s', ['author']) == (1,)
    assert commit_world.one("SELECT count(DISTINCT resolved_by) FROM moderation.media_reports WHERE status = 'resolved'") == (1,)
    assert commit_world.one("SELECT count(*) FROM moderation.media_reports WHERE status = 'pending'") == (0,)


def test_tres_denunciants_alhora_oculten_el_mitja_i_avisen_un_sol_cop(commit_world, django_db_blocker, services):
    commit_world.set_media_status('visible')
    jobs = [create_job(services, commit_world, u) for u in ('rep1', 'rep2', 'rep3')]
    results = run_parallel(django_db_blocker, jobs)
    assert all(kind == 'ok' for kind, _ in results), results
    assert commit_world.one('SELECT status FROM refuges.refuge_media WHERE key = %s', [KEY]) == ('hidden_pending_review',)
    assert commit_world.one("SELECT count(*) FROM moderation.moderation_notices WHERE type = 'content_hidden'") == (1,)
    assert sum(1 for _, r in results if r['media_hidden']) == 1


def test_dos_denunciants_greus_alhora_amaguen_i_avisen_un_sol_cop(commit_world, django_db_blocker, services):
    commit_world.set_media_status('visible')
    jobs = [create_job(services, commit_world, u, 'my_image') for u in ('rep1', 'rep2')]
    results = run_parallel(django_db_blocker, jobs)
    assert all(kind == 'ok' for kind, _ in results), results
    assert commit_world.one("SELECT count(*) FROM moderation.moderation_notices WHERE type = 'content_hidden'") == (1,)
    assert sum(1 for _, r in results if r['media_hidden']) == 1


def test_el_mateix_denunciant_alhora_dues_vegades_nomes_n_escriu_una(commit_world, django_db_blocker, services):
    commit_world.set_media_status('visible')
    jobs = [create_job(services, commit_world, 'rep1'), create_job(services, commit_world, 'rep1')]
    results = run_parallel(django_db_blocker, jobs)
    assert sorted(kind for kind, _ in results) == ['err', 'ok'], results
    assert [type(r) for kind, r in results if kind == 'err'] == [services.AlreadyReported]
    assert commit_world.one('SELECT count(*) FROM moderation.media_reports') == (1,)


@pytest.mark.parametrize('action', ['dismiss', 'remove_and_strike'])
def test_una_denuncia_en_curs_no_queda_pendent_sobre_un_mitja_ja_resolt(
        commit_world, django_db_blocker, services, action):
    first = commit_world.report('rep1')
    reported = threading.Event()

    def report_job():
        with rls_context(uid='rep2'):
            services.create_report(reporter_uid='rep2', refuge_id=commit_world.refuge, media_key=KEY, reason='my_image')
            reported.set()
            deadline = time.monotonic() + 10                      # no es compromet fins que l'admin espera el mitjà
            while time.monotonic() < deadline:
                with connection.cursor() as cur:
                    cur.execute('SELECT count(*) FROM pg_locks '
                                'WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))')
                    if cur.fetchone()[0]:
                        return
                time.sleep(0.05)
            raise AssertionError("l'admin no ha esperat")

    def admin_job():
        assert reported.wait(timeout=10)
        return resolve_job(services, first, 'adm', action)()

    results = run_parallel(django_db_blocker, [report_job, admin_job])
    assert [kind for kind, _ in results] == ['ok', 'ok'], results
    assert len(results[1][1]['resolved_report_ids']) == 2
    assert commit_world.one("SELECT count(*) FROM moderation.media_reports WHERE status = 'pending'") == (0,)


# =================================== textos ===================================

@pytest.fixture
def experience(commit_world, r2store):
    """Una experiència de `author` amb la foto `KEY`; en retorna l'id."""
    [experience] = commit_world.one("INSERT INTO activity.experiences (refuge_id, creator_uid, comment, condition) "
                                    "VALUES (%s, 'author', 'Text', 2) RETURNING id::text", [commit_world.refuge])
    commit_world.one('UPDATE refuges.refuge_media SET experience_id = %s WHERE key = %s RETURNING key',
                     [experience, KEY])
    r2store.store[KEY] = b'imatge'
    return experience


def text_report(world, experience, reason='hate_speech'):
    return world.one("INSERT INTO moderation.media_reports (refuge_id, content_type, content_id, content_text, "
                     "reporter_uid, reason, legal_hold, media_creator_uid) "
                     "VALUES (%s, 'experience', %s, 'Text', 'rep1', %s, %s, 'author') RETURNING id::text",
                     [world.refuge, experience, reason, reason == 'child_sexual_abuse'])[0]


def text_resolve_job(services, report_id, admin):
    def job():
        with rls_context(uid=admin, is_admin=True):
            return services.resolve_text_report(report_id=report_id, action='remove_and_strike', statement='motiu',
                                                admin_uid=admin)
    return job


def wait_until_blocking(who):
    """Espera que una altra connexió esperi un bloqueig d'aquesta."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with connection.cursor() as cur:
            cur.execute('SELECT count(*) FROM pg_locks '
                        'WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))')
            if cur.fetchone()[0]:
                return
        time.sleep(0.05)
    raise AssertionError(f'{who} no ha esperat')


def test_la_foto_i_el_text_d_una_experiencia_es_resolen_alhora(commit_world, experience, django_db_blocker, services):
    """El de la foto ja la té bloquejada quan arriba el del text: si aquest tingués l'usuari, s'interbloquejarien."""
    photo, text = commit_world.report('rep1'), text_report(commit_world, experience)
    holding = threading.Event()

    def photo_job():
        with rls_context(uid='adm', is_admin=True):
            with connection.cursor() as cur:
                cur.execute('SELECT 1 FROM refuges.refuge_media WHERE key = %s FOR UPDATE', [KEY])
            holding.set()
            wait_until_blocking('el del text')
            return services.resolve_report(report_id=photo, action='remove_and_strike', statement='motiu',
                                           admin_uid='adm')

    def text_job():
        assert holding.wait(timeout=10)
        return text_resolve_job(services, text, 'adm2')()

    results = run_parallel(django_db_blocker, [photo_job, text_job])
    assert [kind for kind, _ in results] == ['ok', 'ok'], results
    assert commit_world.one('SELECT moderation_strikes FROM users.users WHERE uid = %s', ['author']) == (2,)


def test_una_denuncia_de_text_en_curs_entra_a_la_decisio(commit_world, experience, django_db_blocker, services):
    first = text_report(commit_world, experience)
    reported = threading.Event()

    def report_job():
        with rls_context(uid='rep2'):
            services.create_text_report(reporter_uid='rep2', content_type='experience', content_id=experience,
                                        reason='hate_speech')
            reported.set()
            wait_until_blocking("l'admin")

    def admin_job():
        assert reported.wait(timeout=10)
        return text_resolve_job(services, first, 'adm')()

    results = run_parallel(django_db_blocker, [report_job, admin_job])
    assert [kind for kind, _ in results] == ['ok', 'ok'], results
    assert len(results[1][1]['resolved_report_ids']) == 2


def test_denunciar_un_text_que_s_esta_retirant_es_404(commit_world, experience, django_db_blocker, services):
    first = text_report(commit_world, experience)
    resolved = threading.Event()

    def admin_job():
        with rls_context(uid='adm', is_admin=True):
            services.resolve_text_report(report_id=first, action='remove', statement='motiu', admin_uid='adm')
            resolved.set()
            wait_until_blocking('el denunciant')

    def report_job():
        assert resolved.wait(timeout=10)
        with rls_context(uid='rep2'):
            services.create_text_report(reporter_uid='rep2', content_type='experience', content_id=experience,
                                        reason='hate_speech')

    results = run_parallel(django_db_blocker, [admin_job, report_job])
    assert results[0][0] == 'ok' and isinstance(results[1][1], services.TextNotFound), results
    assert commit_world.one("SELECT count(*) FROM moderation.media_reports WHERE status = 'pending'") == (0,)


@pytest.mark.parametrize('first', ['descartar', 'esborrar'])
def test_descartar_mentre_l_autor_esborra_el_compte_no_deixa_el_text(
        commit_world, experience, django_db_blocker, services, first):
    """Una denúncia CSAM descartada sobreviu a l'autor sense el text, acabi abans qui acabi."""
    report_id = text_report(commit_world, experience, reason='child_sexual_abuse')
    started = threading.Event()

    def dismiss():
        services.resolve_text_report(report_id=report_id, action='dismiss', statement='motiu', admin_uid='adm')

    def delete_author():
        with connection.cursor() as cur:
            cur.execute("DELETE FROM users.users WHERE uid = 'author'")

    def job(action, context, is_first):
        def run():
            if not is_first:
                assert started.wait(timeout=10)
            with rls_context(**context):
                action()
                if is_first:
                    started.set()
                    wait_until_blocking("l'altre")
        return run

    results = run_parallel(django_db_blocker, [
        job(dismiss, {'uid': 'adm', 'is_admin': True}, first == 'descartar'),
        job(delete_author, {'uid': 'author'}, first == 'esborrar')])
    assert [kind for kind, _ in results] == ['ok', 'ok'], results
    assert commit_world.one('SELECT action, content_text, media_creator_uid FROM moderation.media_reports') == (
        'dismiss', '', None)
