"""
Solapaments simultanis: qui fixa dates agafa abans el bloqueig del calendari del refugi, de manera que el perdedor rep
`OverlappingRenovation` (409) i mai un interbloqueig a la comprovació de l'`EXCLUDE` (500). Dades compromeses de debò.
"""
import pytest
from django.db import connection

from apps.core.rls import rls_context
from apps.core.tests.concurrency import start_blocked
from apps.renovations import services
from apps.renovations.tests.helpers import LINK, day
from apps.visits.tests.conftest import commit_world  # noqa: F401  (fixture)
from apps.visits.tests.integracio.test_concurrency import run_parallel

pytestmark = [pytest.mark.db_infra, pytest.mark.integration, pytest.mark.slow, pytest.mark.real_permissions]


def create(uid, refuge_id, ini=5, fin=10):
    with rls_context(uid=uid):
        return services.create_renovation(uid, refuge_id=refuge_id, ini_date=day(ini), fin_date=day(fin),
                                          description='x', group_link=LINK)


@pytest.mark.parametrize('action', ['create', 'update'])
def test_qui_arriba_segon_espera_i_rep_la_reforma_en_conflicte(commit_world, django_db_blocker, action):  # noqa: F811
    with django_db_blocker.unblock():
        rid, _ = commit_world(2)
        own = create('c1', rid, 20, 25) if action == 'update' else None

        def second():
            if action == 'create':
                return create('c1', rid, 8, 12)
            with rls_context(uid='c1'):
                return services.update_renovation(own.pk, 'c1', ini_date=day(8))

        with rls_context(uid='c0'):
            first = services.create_renovation('c0', refuge_id=rid, ini_date=day(5), fin_date=day(10),
                                               description='x', group_link=LINK)
            locktype, finish = start_blocked(connection, second)
        kind, error = finish()
        assert locktype == 'advisory'                 # espera el calendari, no la fila d'un `INSERT` ja fet (deadlock)
        assert kind == 'err' and isinstance(error, services.OverlappingRenovation), error
        assert error.renovation.pk == first.pk


def test_editar_sense_canviar_les_dates_no_espera_el_calendari(commit_world, django_db_blocker):  # noqa: F811
    with django_db_blocker.unblock():
        rid, _ = commit_world(2)
        own = create('c1', rid, 20, 25)

        def edit():
            with rls_context(uid='c1'):
                return services.update_renovation(own.pk, 'c1', description='y', ini_date=day(20))

        with rls_context(uid='c0'):
            services.create_renovation('c0', refuge_id=rid, ini_date=day(5), fin_date=day(10), description='x',
                                       group_link=LINK)
            locktype, finish = start_blocked(connection, edit)
        assert locktype is None and finish()[0] == 'ok'


def test_moltes_reformes_solapades_a_la_vegada_nomes_en_prospera_una(commit_world, django_db_blocker):  # noqa: F811
    rid, uids = commit_world(8)
    results = run_parallel(django_db_blocker, [lambda uid=uid: create(uid, rid) for uid in uids])
    assert [r[0] for r in results].count('ok') == 1, results
    assert all(isinstance(r[1], services.OverlappingRenovation) for r in results if r[0] == 'err'), results
