from types import SimpleNamespace

import pytest

from apps.renovations.tests.helpers import make_refuge, make_user, renovation_models


@pytest.fixture
def RN():
    return renovation_models()


@pytest.fixture
def world():
    for uid in ('u1', 'u2', 'u3', 'u4', 'adm'):
        make_user(uid, username=f'name-{uid}')
    return SimpleNamespace(refuge=make_refuge(name='R1'), refuge2=make_refuge(name='R2', lat=43))
