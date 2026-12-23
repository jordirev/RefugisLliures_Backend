"""
Concurrencia: apuntar-se alhora al mateix (refugi, data) es un `INSERT ... ON CONFLICT DO NOTHING` per usuari, de manera
que ningu espera ningu ni cap peticio falla amb un 500. Dues peticions simultanies del mateix usuari: una te exit i
l'altra `AlreadyRegistered` (la PK composta ho garanteix).

Cada fil usa la seva propia connexio `app`; les dades es comprometen de debo amb la connexio `migrator` (fixture
`commit_world`, que les esborra abans i despres).
"""
import threading
from datetime import timedelta

import pytest
from django.db import connection, connections, transaction

from apps.core.rls import rls_context, system_context
from apps.core.tests.concurrency import start_blocked
from apps.visits.tests.helpers import today, visit_services

pytestmark = [pytest.mark.db_infra, pytest.mark.integration, pytest.mark.slow, pytest.mark.real_permissions]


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


def participants(migrator_db):
    """`{uid: num_visitors}` del que hi ha comes a la BD (cada test fa servir una sola visita)."""
    with migrator_db.cursor() as cur:
        cur.execute('SELECT user_uid, num_visitors FROM activity.visit_participants ORDER BY 1')
        return dict(cur.fetchall())


def test_primeres_inscripcions_simultanees_comparteixen_la_visita(commit_world, migrator_db, django_db_blocker):
    rid, uids = commit_world(8)
    S = visit_services()
    when = today() + timedelta(days=5)

    def make_job(uid):
        def job():
            with rls_context(uid=uid):
                return S.create_visit(uid, rid, when, 2)
        return job

    results = run_parallel(django_db_blocker, [make_job(u) for u in uids])
    assert [r[0] for r in results] == ['ok'] * 8, results
    assert participants(migrator_db) == {u: 2 for u in uids}
    # Cada resposta es llegeix abans del seu COMMIT: el total que veu pot no incloure els qui comitegen despres
    # (READ COMMITTED), de manera que «l'ultim veu tothom» no es garantit. El total final si: 8 x 2.
    assert all(2 <= r[1].total_visitors <= 16 for r in results)
    with django_db_blocker.unblock(), system_context(), connection.cursor() as cur:
        cur.execute('SELECT total_visitors FROM activity.refuge_visit_totals')
        assert cur.fetchall() == [(16,)]


def test_mateix_usuari_dues_vegades_nomes_una_te_exit(commit_world, migrator_db, django_db_blocker):
    rid, (uid,) = commit_world(1)
    S = visit_services()
    when = today() + timedelta(days=5)

    def job():
        with rls_context(uid=uid):
            return S.create_visit(uid, rid, when, 3)

    results = run_parallel(django_db_blocker, [job, job, job])
    oks = [r for r in results if r[0] == 'ok']
    errs = [r[1] for r in results if r[0] == 'err']
    assert len(oks) == 1, results
    assert len(errs) == 2 and all(isinstance(e, S.AlreadyRegistered) for e in errs), errs
    assert participants(migrator_db) == {uid: 3}


def test_actualitzacions_simultanees_de_diferents_usuaris_no_es_pisen(commit_world, migrator_db, django_db_blocker):
    """Sense `visitors` reescrit sencer (lost updates de Firestore): el total es la suma de les files."""
    rid, uids = commit_world(6)
    S = visit_services()
    when = today() + timedelta(days=5)
    for u in uids:
        with rls_context(uid=u):
            S.create_visit(u, rid, when, 1)

    def make_job(uid):
        def job():
            with rls_context(uid=uid):
                return S.update_visit(uid, rid, when, 4)
        return job

    results = run_parallel(django_db_blocker, [make_job(u) for u in uids])
    assert [r[0] for r in results] == ['ok'] * 6, results
    assert participants(migrator_db) == {u: 4 for u in uids}


# ---------- s'apunta algu mentre se'n va l'ultim ----------

@pytest.mark.parametrize('first,second', [('join', 'leave'), ('leave', 'join'), ('join', 'delete_user')])
def test_apuntar_se_i_anar_se_n_l_ultim_no_s_esperen_ni_es_trepitgen(
        commit_world, migrator_db, django_db_blocker, first, second):
    """`u0` hi es sol i se'n va (o s'esborra el compte) mentre `u1` s'hi apunta: nomes hi queda `u1`."""
    rid, (u0, u1) = commit_world(2)
    S = visit_services()
    when = today() + timedelta(days=5)

    def join():
        with rls_context(uid=u1):
            S.create_visit(u1, rid, when, 2)

    def leave():
        with rls_context(uid=u0):
            S.remove_visitor(u0, rid, when)

    def delete_user():
        with system_context(), connection.cursor() as cur:
            cur.execute('DELETE FROM users.users WHERE uid = %s', [u0])

    jobs = {'join': join, 'leave': leave, 'delete_user': delete_user}
    with django_db_blocker.unblock():
        with rls_context(uid=u0):
            S.create_visit(u0, rid, when, 1)
        with transaction.atomic():
            jobs[first]()
            locktype, finish = start_blocked(connection, jobs[second])
        assert finish() == ('ok', None)
    assert locktype is None
    assert participants(migrator_db) == {u1: 2}


def test_apuntar_se_mentre_s_esborra_el_refugi_es_refuge_not_found(commit_world, migrator_db, django_db_blocker):
    """L'esborrat encara no ha comes: la comprovacio de la FK l'espera i despres no hi ha refugi (404, no 500)."""
    rid, (u0,) = commit_world(1)
    S = visit_services()

    def join():
        with rls_context(uid=u0):
            S.create_visit(u0, rid, today() + timedelta(days=5), 1)

    with django_db_blocker.unblock():
        with transaction.atomic(using='migrator'), migrator_db.cursor() as cur:
            cur.execute('DELETE FROM refuges.refuges WHERE id = %s', [rid])
            locktype, finish = start_blocked(migrator_db, join)
        kind, exc = finish()
    assert locktype is not None
    assert kind == 'err' and isinstance(exc, S.RefugeNotFound), exc
    assert participants(migrator_db) == {}


@pytest.mark.parametrize('parent', ['refuges.refuges', 'users.users'])
def test_esborrar_el_refugi_o_l_usuari_mentre_s_apunta_no_deixa_cap_fila(
        commit_world, migrator_db, django_db_blocker, parent):
    """Apuntar-se encara no ha comes: l'esborrat l'espera i la cascada ja veu la fila nova."""
    rid, (u0,) = commit_world(1)

    def delete_parent():
        with connections['migrator'].cursor() as cur:
            cur.execute(f'DELETE FROM {parent}')

    with django_db_blocker.unblock():
        with rls_context(uid=u0):
            visit_services().create_visit(u0, rid, today() + timedelta(days=5), 1)
            locktype, finish = start_blocked(connection, delete_parent)
        assert finish() == ('ok', None)
    assert locktype is not None
    assert participants(migrator_db) == {}


@pytest.mark.parametrize('round_', range(5))
def test_carrera_lliure_join_i_leave_sense_errors(commit_world, migrator_db, django_db_blocker, round_):
    rid, (u0, u1, u2) = commit_world(3)
    S = visit_services()
    when = today() + timedelta(days=5)
    with rls_context(uid=u0):
        S.create_visit(u0, rid, when, 1)

    def leave():
        with rls_context(uid=u0):
            return S.remove_visitor(u0, rid, when)

    def make_join(uid):
        def job():
            with rls_context(uid=uid):
                return S.create_visit(uid, rid, when, 2)
        return job

    results = run_parallel(django_db_blocker, [leave, make_join(u1), make_join(u2)])
    assert [r[0] for r in results] == ['ok'] * 3, results
    assert participants(migrator_db) == {u1: 2, u2: 2}


def test_se_n_va_l_ultim_i_el_mateix_usuari_torna_a_apuntar_no_fa_deadlock(commit_world, migrator_db, django_db_blocker):
    rid, (u0,) = commit_world(1)
    S = visit_services()
    when = today() + timedelta(days=5)
    with rls_context(uid=u0):
        S.create_visit(u0, rid, when, 1)

    def leave():
        with rls_context(uid=u0):
            return S.remove_visitor(u0, rid, when)

    def join():
        with rls_context(uid=u0):
            return S.create_visit(u0, rid, when, 3)

    results = run_parallel(django_db_blocker, [leave, join])
    for kind, val in results:
        assert kind == 'ok' or isinstance(val, (S.AlreadyRegistered, S.NotRegistered, S.VisitNotFound)), results
    assert participants(migrator_db) in ({}, {u0: 3}, {u0: 1})
