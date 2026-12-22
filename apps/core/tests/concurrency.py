"""Ajuda per provar carreres de manera determinista amb dues connexions de debò (dades compromeses; sense `sleep` fix)."""
import threading
import time

from django.db import connections

_BLOCKED_SQL = ('SELECT l.locktype FROM pg_locks l WHERE NOT l.granted '
                'AND pg_backend_pid() = ANY(pg_blocking_pids(l.pid))')


def start_blocked(connection, job, timeout=4):
    """
    Arrenca `job()` en un altre fil i torna quan la transacció oberta de `connection` ja el fa esperar (menys que el
    `lock_timeout` de 5 s del rol `app`). Retorna `(tipus de bloqueig | None, finish)`; `finish()` s'ha de cridar un cop
    acabada la transacció i dóna `('ok', valor)` o `('err', excepció)`.
    """
    result = []

    def worker():
        try:
            result.append(('ok', job()))
        except Exception as exc:                                  # noqa: BLE001
            result.append(('err', exc))
        finally:
            connections.close_all()

    thread = threading.Thread(target=worker)
    thread.start()
    locktype, deadline = None, time.monotonic() + timeout
    while locktype is None and thread.is_alive() and time.monotonic() < deadline:
        with connection.cursor() as cur:
            cur.execute(_BLOCKED_SQL)
            row = cur.fetchone()
        locktype = row[0] if row else None
        time.sleep(0.02)

    def finish():
        thread.join(timeout=30)
        return result[0]

    return locktype, finish
