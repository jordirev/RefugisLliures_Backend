"""`GET /api/health/`: l'únic endpoint pensat per a un monitor extern."""


def test_el_servidor_i_la_bd_estan_be(anonymous):
    response = anonymous.get('/health/')
    assert response.status_code == 200
    assert response.json() == {'status': 'healthy', 'message': 'API operativa', 'firebase': True, 'database': True}


def test_nomes_accepta_get(anonymous):
    for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        assert anonymous.request(method, '/health/').status_code == 405, method
