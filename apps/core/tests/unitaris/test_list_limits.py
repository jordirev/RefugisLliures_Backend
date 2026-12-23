"""Les llistes de l'API miren la llargada abans de validar els elements, amb el mateix error de sempre."""
from unittest.mock import patch

import pytest
from rest_framework import serializers

from apps.core.serializers import BoundedListField
from apps.proposals.serializers import PayloadSerializer
from apps.uploads.serializers import UploadConfirmSerializer, UploadIntentCreateSerializer

pytestmark = [pytest.mark.unit]

DRF_MESSAGE = 'Ensure this field has no more than 10 elements.'
GOOD_FILE = {'content_type': 'image/png', 'size': 1}
CASES = [
    (UploadIntentCreateSerializer, 'files', GOOD_FILE, {}, 'Com a màxim 10 fitxers per petició'),
    (UploadConfirmSerializer, 'upload_ids', 'a', None, DRF_MESSAGE),
    (PayloadSerializer, 'links', 'https://a.org/', 'x', DRF_MESSAGE),
]


@pytest.mark.parametrize('serializer_class, field, good, bad, message', CASES, ids=[case[1] for case in CASES])
def test_una_llista_massa_llarga_no_arriba_a_validar_cap_element(serializer_class, field, good, bad, message):
    for data in ([good] * 11, [bad] * 11, [bad] * 100_000):
        serializer = serializer_class(data={field: data})
        child = serializer.fields[field].child
        with patch.object(child, 'run_validation', wraps=child.run_validation) as validated:
            assert not serializer.is_valid()
        assert serializer.errors[field] == [message]
        validated.assert_not_called()


@pytest.mark.parametrize('serializer_class, field, good, bad, message', CASES, ids=[case[1] for case in CASES])
def test_fins_a_10_elements_es_validen_un_a_un(serializer_class, field, good, bad, message):
    serializer = serializer_class(data={field: [good] * 9 + [bad]})
    serializer.is_valid()
    assert list(serializer.errors[field]) == [9]


@pytest.mark.parametrize('data', [['a'] * 3, ['a'] * 4, ['a', None], [], 'text', {'a': 1}, 5, None])
def test_mateix_resultat_que_el_camp_de_drf(data):
    def outcome(field_class):
        try:
            return field_class(child=serializers.CharField(), max_length=3, allow_empty=False).run_validation(data)
        except serializers.ValidationError as exc:
            return exc.get_full_details()
    assert outcome(BoundedListField) == outcome(serializers.ListField)
