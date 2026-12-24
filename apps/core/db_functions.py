"""Expressions de BD compartides pels models: `db_default` i peces dels `CHECK`."""
from django.db.models import DateTimeField, F, Func, IntegerField, TextField, UUIDField, Value
from django.db.models.lookups import Exact, LessThanOrEqual

# `DEFAULT uuidv7()` de Postgres 18: l'únic generador d'ID (Django el recupera amb `RETURNING`).
UUIDV7 = Func(function='uuidv7', output_field=UUIDField())
# Blancs que `btrim` retalla als CHECK (per defecte només treu espais: «\n\t» passaria com a text).
BLANK_CHARS = ' \t\n\r\f\v'


class TransactionNow(Func):
    """`now()` de PostgreSQL (instant d'inici de la transacció). `Now()` de Django usa `STATEMENT_TIMESTAMP()`."""

    function = 'NOW'
    output_field = DateTimeField()
    arity = 0


def btrim(column):
    """`btrim(column, <blancs>)`."""
    return Func(F(column), Value(BLANK_CHARS), function='btrim', output_field=TextField())


def char_length(column):
    return Func(F(column), function='char_length', output_field=IntegerField())


def not_blank_max_length(column, max_length):
    """`btrim(column, <blancs>) <> '' AND char_length(column) <= max_length` (mateixa regla que el serializer)."""
    return ~Exact(btrim(column), Value('')) & LessThanOrEqual(char_length(column), Value(max_length))
