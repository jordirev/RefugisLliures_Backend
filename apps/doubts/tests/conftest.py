import pytest

from apps.doubts.tests.helpers import doubt_models, make_refuge, make_user


@pytest.fixture
def DM():
    return doubt_models()


@pytest.fixture
def RM():
    from apps.refuges import models
    return models


@pytest.fixture
def selectors():
    from apps.doubts import selectors
    return selectors


@pytest.fixture
def services():
    from apps.doubts import services
    return services


@pytest.fixture
def world():
    for uid in ('u1', 'u2', 'u3', 'adm'):
        make_user(uid)
    return make_refuge(name='Refugi A'), make_refuge(name='Refugi B', lat=43.0)
