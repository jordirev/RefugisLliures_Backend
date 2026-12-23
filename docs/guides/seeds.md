# Guia — Dades de prova (seeds)

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Seeds modulars per app: carregues només l'app que vols provar (les apps que necessita es carreguen soles) i després el cleanup deixa la base de dades com estava **[FET]**.

```bash
python manage.py seed --list           # apps disponibles i què necessita cadascuna
python manage.py seed visits           # core + visits
python manage.py seed visits doubts    # diverses apps
python manage.py seed                  # totes
python manage.py seed_cleanup visits   # esborra visits i les apps que en depenen
python manage.py seed_cleanup          # esborra totes les dades de prova
```

- **On s'executa**: només en un Postgres local (`USE_TEST_DATABASE=1`) o a la branca `dev` de Neon (`NEON_BRANCH=dev` a `env/.env.development`). Amb `PRODUCTION`/`RENDER` o qualsevol altra branca, la comanda falla sense escriure res **[FET]**.
- **`seed` és repetible**: primer esborra les dades de prova que hi hagués i després carrega les que demanes, tot en una transacció. Si falla, no queda res a mitges **[FET]**.
- **R2**: les seeds no pugen cap fitxer. Els mitjans de prova són files amb una clau que no existeix a R2: l'API en retorna la URL, però la imatge no es veu **[FET]**.

## Com sap el cleanup què ha d'esborrar
Tot el que crea una seed porta una marca que cap dada real pot tenir (`apps/core/seeding/base.py`):

| Què | Marca |
|---|---|
| Usuaris | UID `seed-…` (`seed-anna`, `seed-biel`, `seed-carla`, `seed-admin`, `seed-sense-edat`, `seed-bloquejat`) |
| Ids | `5eed0000-0000-7000-8000-…`, deterministes: `seed_id('llac')` dona sempre el mateix |
| Refugis | nom `[seed] …`, al mig de l'Atlàntic (lluny de qualsevol refugi real) |

Els [tests e2e](e2e.md) carreguen i netegen aquestes seeds sols.

El cleanup també recull el que han creat les **peticions** fetes amb aquests usuaris i refugis: un refugi nascut d'una proposta aprovada (si el nom comença per `[seed] `), una denúncia CSAM que sobreviu a l'esborrat de l'usuari, l'auditoria del sistema… **[FET]** (`apps/core/tests/integracio/test_seeding.py`). `seeding.fingerprint()` resumeix el contingut de totes les taules; els tests el comparen abans i després.

⚠️ Fes les proves **sobre els refugis de prova**. Si un usuari `seed-…` valora un refugi real, la valoració s'esborra, però la mitjana de condició del refugi no es recalcula (disseny del *trigger*: [deep-dives/condition-average.md](../deep-dives/condition-average.md)).

⚠️ `user.deleted` no desa cap identificador (RGPD): si esborres un usuari de prova per l'API, aquesta entrada d'auditoria es queda fins que caduca **[FET]**.

## Afegir la seed d'una app
Crea `apps/<app>/seeds.py` amb tres noms; `seed` el descobreix sol:

```python
REQUIRES = ('core',)                              # core = usuaris i refugis base
CLEANUP = [('activity.taula', 'starts_with(creator_uid, %(uid)s)')]     # marques: %(uid)s, %(id)s, %(name)s

def load(s):
    s.create(Model, id=seed_id('etiqueta'), creator_id=seed_uid('anna'), refuge_id=seed_id('llac'))
```
`CLEANUP` va de les taules filles a les pares. Afegeix l'app a `APPS` del test d'integració, que comprova que es carrega sola i que el cleanup ho deixa tot igual.
