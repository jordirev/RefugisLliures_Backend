# Flux 14 — Límit de peticions

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Cada usuari té un cubell de fitxes per tipus d'operació (*token bucket*). Una petició en gasta una i les fitxes tornen **de mica en mica**, no de cop. Amb el cubell buit, la resposta és 429 **[FET]** (`apps/core/rate_limit.py`). Qui continua trucant sense esperar queda [bloquejat](#bloqueig-automàtic-fet) una estona.

## Cubells [FET]
| Cubell | Rutes | Seguides | En torna una cada | Per què |
|---|---|---|---|---|
| `catalog` | `GET /refuges/` (mapa, cerca i filtres) | 10 | 3 min | La més cridada i la que més dades envia: uns 415 KB comprimits, i Render n'inclou 5 GB al mes |
| `upload_confirm` | `POST /media/upload-intents/confirm/` | 10 | 1 min | Recodifica fotos i vídeos: memòria i fins a uns 25 s de l'únic worker |
| `upload_intent` | `POST /media/upload-intents/` | 20 | 30 s | Obre la porta a R2 |
| `elevation` | `GET /refuges/elevation/` | 15 | 1 min | Espera fins a 5 s un proveïdor extern |
| `review_queue` | `POST` de propostes i denúncies | 10 | 6 min | Omplen la cua dels admins; una denúncia pot amagar una foto |
| `content` | `POST` de dubtes, respostes, experiències i reformes | 20 | 1 min | Textos que veu tothom |
| `signup` | `POST /users/` | 20 **per IP** | 3 min | Comptes en massa: cada compte té un UID nou |
| `account` | `PATCH`/`DELETE` del perfil, avatar i edat, i còpia de les dades | 10 | 1 min | Dades i esborrat del compte |
| `health`, `docs` | `/api/health/`, Swagger i ReDoc | 30 / 20 | 2 s / 30 s | Públiques; el health check desperta Neon |
| `read`, `write` | Tota la resta, també les rutes noves | 300 / 30 | 0,5 s / 2 s | Baixar una zona del mapa són quatre lectures per refugi, i n'hi ha de 187 refugis |

A més, compten alhora:

| Cubell | Què hi compta | Seguides | En torna una cada |
|---|---|---|---|
| `total` | Tot el que fa un compte (o, sense sessió, una IP: el triple) | 10.000 | 40 s |
| `photos` | Els **fitxers** que es demana pujar; un vídeo en val 10 | 200 | 5 min |
| `<operació>_ip` | `catalog`, `elevation`, `upload_*`, `content` i `review_queue` de tots els comptes d'una IP | 10 vegades el d'un compte | |
| `gate` | Tot el que ve d'una IP, també un token dolent o una ruta que no existeix. En memòria, abans de verificar el token (`IpGateMiddleware`) | 600 | 0,2 s |
| `anonymous` | Tot el trànsit sense sessió, de totes les IP juntes (menys `health` i `docs`). En memòria | 1.200 | 0,5 s |
| `anonymous_catalog` | El catàleg sense sessió, de totes les IP juntes | 300 | 30 s |

- **Qui compta:** l'UID verificat; sense sessió, la IP. Dos usuaris de la mateixa xarxa no es molesten, llevat de l'alta i dels cubells per IP.
- **Usuaris de cop:** `GET /users/?uids=…` gasta una fitxa de `read`, de `total` i de `gate` per cada UID (fins a 50), igual que demanar-los un a un. Així no és més fàcil recórrer usuaris. Una ruta nova que en torni uns quants de cop ha de fer el mateix (`_request_cost`).
- **Admins:** cinc vegades més, sense `total` ni `photos`, i no es bloquegen mai.
- **Canviar un límit:** `BUCKETS` i les constants del costat. **Posar una ruta a un altre cubell:** `ROUTES`.

## Bloqueig automàtic [FET]
300 rebuigs en 10 minuts bloquegen el compte a tota l'API: **1 h** el primer cop, **24 h** el segon i **30 dies** a partir del tercer. El recompte es posa a zero al cap de 30 dies sense cap bloqueig.

- Un rebuig en pujar fotos val per 5: n'hi ha prou amb 60.
- Sense sessió es bloqueja la IP, amb el triple de marge. Això no afecta qui hi entra amb sessió: darrere d'una IP hi pot haver molta gent.
- Tres comptes bloquejats en un dia des de la mateixa IP també la bloquegen: ni lectures sense sessió ni comptes nous.
- Un compte bloquejat encara es pot esborrar (RGPD).
- **Per què no hi cau ningú legítim:** l'app espera el que diu `Retry-After`, fa cua amb les lectures i no insisteix amb el que té pendent d'enviar. Un client nou que faci moltes peticions ha de fer el mateix.
- **Veure'ls i treure'ls:** `python manage.py unblock_user --list` i `unblock_user <uid>` ([guia](../guides/admin-management.md#6-desbloquejar-un-usuari)). Queda a l'auditoria (`security.user_rate_blocked`).

**Atac repartit:** si es buida `anonymous` o `anonymous_catalog`, qui no té sessió rep 429 i qui en té segueix igual. Al log hi surt `Possible atac repartit` (un cop per minut), i això no bloqueja cap IP.

## Resposta [FET]
`429`, capçalera `Retry-After` i cos:
```json
{"error": "rate_limited", "code": "rate_limited", "message": "Has fet massa peticions seguides…", "retry_after": 42}
```
El bloqueig és un `403` amb la mateixa forma i `code: temporarily_blocked`. `upload-intents` té un altre 429, `too_many_pending_uploads` (quota de 40 pujades pendents): distingeix-los pel `code`.

## Com funciona [FET]
1. `RateLimitMiddleware` va després del de Firebase i actua a `process_view`, abans d'obrir la transacció: una petició rebutjada no toca Postgres. `photos` es cobra a la vista, quan ja se sap quants fitxers són.
2. El cubell és un sol número: l'instant en què tornarà a ser ple. Un script Lua mira el bloqueig i tots els cubells de la petició, i gasta de tots o de cap. Les claus caduquen soles.
3. Cada procés recorda l'últim valor. Un cubell que ja se sap buit, o un bloqueig, es rebutja sense cridar Upstash: un atac no en gasta la quota. Un bloqueig es torna a mirar cada minut, per si l'han tret.
4. Si Upstash no respon en 1 s, dona error o no està configurat, es compta en memòria i no s'hi torna fins al cap de 30 s. Cap petició falla per culpa d'Upstash.

**Cost:** Upstash cobra l'`EVAL` i cada ordre de dins: 4 comandes per petició acceptada (5 a les operacions cares). Les 500.000 gratuïtes al mes donen per a unes 125.000 peticions; després es compta en memòria.

**Privacitat:** a Upstash no hi va cap IP ni UID, només un HMAC amb `SECRET_KEY`. Caduca quan el cubell és ple o, si hi ha hagut un bloqueig, al cap de 30 dies.

**IP del client:** a Render, `CF-Connecting-IP`. Cloudflare respon 403 a qui la intenta enviar (comprovat el 26/12/2026). `X-Forwarded-For` es pot falsejar. Una IPv6 es compta per /64.

## Què no cobreix
- **Entrar, registrar-se i recuperar la contrasenya.** L'app parla directament amb Firebase, sense passar per aquesta API, i la clau web de Firebase és pública: fer passar el login pel backend no tancaria la porta directa. Hi actuen els [límits de Firebase](https://firebase.google.com/docs/auth/limits) (100 comptes nous per hora i IP). El backend només limita la creació del perfil (`signup`).
- **Fotos alhora.** El límit és per usuari i per temps: quatre usuaris confirmant alhora encara poden omplir la memòria ([MILLORES](../MILLORES.md), «Processar les fotos fora de l'API»).
- **Un atac molt gran des de moltes IP:** rebutjar també ocupa el servidor. Això ho ha d'aturar el proxy del davant.
- **Copiar les dades a poc a poc.** El catàleg és públic i l'app el baixa sencer: només es pot fer més lent.

## Variables
`UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`, `RATE_LIMIT_ENABLED` (per defecte `true`), `RATE_LIMIT_IP_HEADER` (clau de `request.META`; per defecte `HTTP_CF_CONNECTING_IP` a Render i buida a la resta).
