"""`parse_uuid`: `UUID` o `None`; mai una excepció (un ID que no és UUID és un 404, no un 500)."""
import uuid

import pytest

from apps.core.ids import parse_uuid

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize('value', ['', 'x', 'abc', None, 12, '12345', 'a' * 40, 'a' * 100, 'a\x00b', '0190aaaa-bbbb'])
def test_el_que_no_es_uuid_es_none(value):
    assert parse_uuid(value) is None


def test_uuid_o_el_seu_text():
    u = uuid.uuid4()
    assert parse_uuid(str(u)) == u and parse_uuid(u) == u
