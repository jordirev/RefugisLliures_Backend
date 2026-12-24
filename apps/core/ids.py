"""Identificadors de l'API: tots són UUID (excepte l'UID de Firebase i les claus d'R2)."""
import uuid
from typing import Optional


def parse_uuid(value) -> Optional[uuid.UUID]:
    """`UUID` o `None` si no ho és (NUL, text lliure, un ID antic de Firestore...): no existeix (404), no és un 500."""
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None
