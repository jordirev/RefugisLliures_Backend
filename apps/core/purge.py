"""Purga per lots compartida pels jobs de retenció (`purge_audit_logs`, `purge_moderation`; §8.3)."""
from typing import Sequence

from django.db import connection

from .rls import system_context


def purge_in_batches(table: str, select_sql: str, params: Sequence, batch_size: int) -> int:
    """
    Esborra de `table` les files que tria `select_sql` (retorna `id`; l'últim paràmetre és el `LIMIT`) fins que no en
    queden; retorna quantes. Cada lot és una transacció curta amb el seu `system_context()` (és un job sense usuari).

    Dues sentències per lot (ids i `DELETE ... = ANY`): un `DELETE ... IN (subconsulta amb LIMIT)` deixava el
    planificador triar un bucle niuat quadràtic amb estadístiques velles.
    """
    total = 0
    while True:
        with system_context():
            with connection.cursor() as cur:
                cur.execute(select_sql, [*params, batch_size])
                ids = [row[0] for row in cur.fetchall()]
                if ids:
                    cur.execute(f'DELETE FROM {table} WHERE id = ANY(%s)', [ids])
        total += len(ids)
        if len(ids) < batch_size:
            return total
