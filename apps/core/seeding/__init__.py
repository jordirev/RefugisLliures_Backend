"""
Dades de prova modulars per app (`python manage.py seed`, `python manage.py seed_cleanup`). Guia: docs/guides/seeds.md.

Cada app amb dades té un `apps/<app>/seeds.py` amb tres noms:

- `REQUIRES`: les apps que necessita per funcionar (es carreguen soles abans).
- `load(s)`: crea les files amb `s.create(Model, ...)`.
- `CLEANUP`: `(taula, condició SQL)` de tot el que pot quedar d'aquesta app, creat per la seed o per una petició feta
  amb un usuari o un refugi de prova.

**Res del que és real es toca.** Tot el que ve d'una seed porta una marca que cap dada real pot tenir, i el cleanup només
esborra per marca: UID `seed-...`, id `5eed0000-0000-7000-8000-...` i refugis amb nom `[seed] ...` (els que neixen
en aprovar una proposta de prova porten un id de la BD, i es reconeixen pel nom).
"""
from .base import (
    ID_PREFIX, IS_SEED_REFUGE, NAME_PREFIX, OF_SEED_REFUGE, UID_PREFIX, Seed, SeedError, mentions_seed_refuge, seed_id,
    seed_name, seed_uid)
from .runner import available, check_target, cleanup, closure, fingerprint, load

__all__ = [
    'ID_PREFIX', 'IS_SEED_REFUGE', 'NAME_PREFIX', 'OF_SEED_REFUGE', 'UID_PREFIX', 'Seed', 'SeedError', 'available',
    'check_target', 'cleanup', 'closure', 'fingerprint', 'load', 'mentions_seed_refuge', 'seed_id', 'seed_name',
    'seed_uid']
