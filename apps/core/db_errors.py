"""Errors de la BD que són regles del domini: es tradueixen pel nom de la restricció, mai pel text."""
from contextlib import contextmanager
from typing import Optional

from django.db import IntegrityError, connection, transaction


def constraint_name(exc: IntegrityError) -> Optional[str]:
    """Nom de la restricció que ha fallat (`diag` de psycopg) o `None`."""
    return getattr(getattr(exc.__cause__, 'diag', None), 'constraint_name', None)


@contextmanager
def fk_checked_now(constraints: dict):
    """
    Dins d'un *savepoint*, comprova **ara** les FK diferides de `constraints` (`SET CONSTRAINTS ... IMMEDIATE`) en lloc
    de deixar-les per al `COMMIT` d'`ATOMIC_REQUESTS`, on un `IntegrityError` seria un 500 fora de la vista. Si el pare
    s'ha esborrat entre la lectura i l'escriptura, l'error surt aquí; a més, la comprovació agafa un `FOR KEY SHARE`
    sobre el pare, que bloqueja l'esborrat concurrent fins al `COMMIT` (i la cascada veurà la fila nova).

    `constraints`: `{nom qualificat: funció sense arguments que crea l'excepció de «el pare ha desaparegut»}`; amb `None`
    la FK també es comprova ara, però l'`IntegrityError` es propaga, com el de qualsevol altra restricció. Les que no hi
    són continuen diferides (no hi posis mai el *constraint trigger* `renovations_requires_link`).
    """
    try:
        with transaction.atomic():
            yield
            with connection.cursor() as cur:
                # noms fixos del codi, mai de l'usuari
                cur.execute(f"SET CONSTRAINTS {', '.join(constraints)} IMMEDIATE")
    except IntegrityError as exc:
        missing = {name.split('.')[1]: error for name, error in constraints.items()}.get(constraint_name(exc))
        if missing is None:
            raise
        raise missing() from exc
