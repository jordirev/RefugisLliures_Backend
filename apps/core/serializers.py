"""Camps de DRF compartits."""
from rest_framework import serializers


class BoundedListField(serializers.ListField):
    """
    `ListField` que mira `max_length` abans de validar els elements, amb el mateix error. El de DRF ho fa després: una
    llista de centenars de milers d'elements els validava tots.
    """

    def run_child_validation(self, data):
        if self.max_length is not None and len(data) > self.max_length:
            self.fail('max_length', max_length=self.max_length)
        return super().run_child_validation(data)
