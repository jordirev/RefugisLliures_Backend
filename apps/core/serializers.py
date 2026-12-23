"""Camps de DRF compartits."""
import re

from rest_framework import serializers

from apps.core.timezone_utils import get_madrid_today

_ISO_DAY = re.compile(r'\d{4}-\d{2}-\d{2}', re.ASCII)


class BoundedListField(serializers.ListField):
    """
    `ListField` que mira `max_length` abans de validar els elements, amb el mateix error. El de DRF ho fa després: una
    llista de centenars de milers d'elements els validava tots.
    """

    def run_child_validation(self, data):
        if self.max_length is not None and len(data) > self.max_length:
            self.fail('max_length', max_length=self.max_length)
        return super().run_child_validation(data)


class PastDateField(serializers.DateField):
    """Dia passat o d'avui (Madrid), estrictament `YYYY-MM-DD` (el `DateField` també accepta `20260105`)."""
    default_error_messages = {'future': 'La data no pot ser futura'}

    def to_internal_value(self, value):
        if not isinstance(value, str) or not _ISO_DAY.fullmatch(value):
            self.fail('invalid', format='YYYY-MM-DD')
        day = super().to_internal_value(value)
        if day > get_madrid_today():
            self.fail('future')
        return day
