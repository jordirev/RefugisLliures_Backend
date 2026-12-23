"""
Esborrat d'usuari / experiència / refugi i intents de pujada (chunk 7; §8.4, §8.5): les FK `ON DELETE CASCADE` de
`upload_intents` (`user_uid`, `refuge_id`, `experience_id`) esborren els intents. Sense la fila, `purge_upload_intents`
ja no troba el fitxer de `quarantine/`: l'esborren `delete_user` (D42) i `delete_experience`; per a un refugi, el
lifecycle d'R2 (TECH_DEBT PR5). Els mitjans ja publicats segueixen el seu propi camí (D22).
"""
import pytest
from botocore.exceptions import EndpointConnectionError

from apps.experiences.tests.helpers import make_experience
from apps.uploads.tests.helpers import (
    api_delete, intent_ids, make_intent, refuge_media_rows, user_claims)

pytestmark = [pytest.mark.db_infra, pytest.mark.django_db, pytest.mark.views, pytest.mark.integration,
              pytest.mark.real_permissions]


def test_delete_user_cascadeja_els_seus_intents_de_qualsevol_estat(client, world, r2store):
    r = world[0]
    e = make_experience(r, 'u1')
    mine = [make_intent('u1', 'avatar'), make_intent('u1', 'refuge', refuge=r),
            make_intent('u1', 'experience', refuge=r, experience_id=e),
            make_intent('u1', 'avatar', status='confirmed', result_key='k/a.webp'),
            make_intent('u1', 'avatar', status='failed', failure_reason='too_large')]
    keep = make_intent('u2', 'refuge', refuge=r)
    for upload_id in (*mine, keep):                           # el confirmat: tornat a pujar amb la mateixa URL
        r2store.put_quarantine(upload_id, b'x')
    resp = api_delete(client, '/api/users/u1/', user_claims('u1'))
    assert resp.status_code == 204, resp.content
    assert intent_ids() == [keep]
    assert r2store.keys() == [f'quarantine/{keep}']                    # D42/RGPD: els originals s'esborren amb l'usuari


def test_delete_user_si_firebase_falla_500_i_els_intents_ja_no_hi_son(client, world, firebase_accounts):
    """D42: Firebase va després del commit; les dades ja són fora encara que el compte quedi."""
    make_intent('u1', 'avatar')
    firebase_accounts.delete_user.side_effect = RuntimeError('firebase caigut')
    assert api_delete(client, '/api/users/u1/', user_claims('u1')).status_code == 500
    assert intent_ids() == []


def test_delete_experiencia_cascadeja_nomes_els_intents_d_aquella_experiencia(client, world, r2store):
    r = world[0]
    e1, e2 = make_experience(r, 'u1'), make_experience(r, 'u1', minutes=1)
    gone = [make_intent('u1', 'experience', refuge=r, experience_id=e1),
            make_intent('adm', 'experience', refuge=r, experience_id=e1),
            make_intent('u1', 'experience', refuge=r, experience_id=e1, status='confirmed', result_key='k/fora.webp')]
    evidence = make_intent('u1', 'experience', refuge=r, experience_id=e1, status='failed',
                           failure_reason='moderation_blocked')
    keep = [make_intent('u1', 'experience', refuge=r, experience_id=e2), make_intent('u1', 'refuge', refuge=r),
            make_intent('u1', 'avatar')]
    for upload_id in (*gone, evidence, *keep):
        r2store.put_quarantine(upload_id, b'x')
    assert api_delete(client, f'/api/experiences/{e1}/', user_claims('u1')).status_code == 200
    assert sorted(intent_ids()) == sorted(keep)
    assert r2store.keys() == sorted(f'quarantine/{pk}' for pk in (evidence, *keep))   # potser és l'única còpia


def test_delete_experiencia_sense_r2_per_a_quarantine_s_esborra_igualment(client, world, r2store):
    e = make_experience(world[0], 'u1')
    make_intent('u1', 'experience', refuge=world[0], experience_id=e)
    r2store.client.delete_objects.side_effect = EndpointConnectionError(endpoint_url='https://r2.test')
    assert api_delete(client, f'/api/experiences/{e}/', user_claims('u1')).status_code == 200
    assert intent_ids() == []


def test_un_intent_pendent_no_publica_res_al_esborrar_l_usuari(client, world):
    make_intent('u1', 'avatar')
    api_delete(client, '/api/users/u1/', user_claims('u1'))
    assert refuge_media_rows() == []
