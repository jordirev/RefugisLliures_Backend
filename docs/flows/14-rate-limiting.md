# Flux 14 — Límit de peticions

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Cada usuari té un cubell de fitxes per tipus d'operació (*token bucket*). Una petició en gasta una i les fitxes tornen **de mica en mica**, no de cop. Amb el cubell buit, la resposta és 429 **[FET]** (`apps/core/rate_limit.py`).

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
| `account` | `PATCH`/`DELETE` del perfil, avatar i edat | 10 | 1 min | Dades i esborrat del compte |
| `health`, `docs` | `/api/health/`, Swagger i ReDoc | 30 / 20 | 2 s / 30 s | Públiques; el health check desperta Neon |
| `read`, `write` | Tota la resta, també les rutes noves | 120 / 30 | 1 s / 2 s | |

- **Qui compta:** l'UID verificat; sense sessió, la IP. Dos usuaris de la mateixa xarxa no es molesten, llevat de l'alta.
- **Admins:** cinc vegades més.
- **Canviar un límit:** `BUCKETS`. **Posar una ruta a un altre cubell:** `ROUTES`.

## Resposta [FET]
`429`, capçalera `Retry-After` i cos:
```json
{"error": "rate_limited", "code": "rate_limited", "message": "Has fet massa peticions seguides…", "retry_after": 42}
```
`upload-intents` té un altre 429, `too_many_pending_uploads` (quota de 40 pujades pendents): distingeix-los pel `code`.

## Com funciona [FET]
1. `RateLimitMiddleware` va després del de Firebase i actua a `process_view`, abans d'obrir la transacció: una petició rebutjada no toca Postgres. Un 401 per token absent o invàlid surt abans i no gasta cap fitxa: no arriba a la BD.
2. El cubell és un sol número: l'instant en què tornarà a ser ple. Un script Lua el llegeix i l'actualitza de manera atòmica, i la clau caduca sola.
3. Cada procés recorda l'últim valor. Un cubell que ja se sap buit es rebutja sense cridar Upstash: un atac no en gasta la quota.
4. Si Upstash no respon en 1 s, dona error o no està configurat, es compta en memòria i no s'hi torna fins al cap de 30 s. Cap petició falla per culpa d'Upstash.

**Cost:** Upstash cobra l'`EVAL` i cada ordre de dins: 3 comandes per petició acceptada. Les 500.000 gratuïtes al mes donen per a unes 166.000 peticions; després es compta en memòria.

**Privacitat:** a Upstash no hi va cap IP ni UID, només un HMAC amb `SECRET_KEY`, i caduca quan el cubell és ple.

**IP del client:** a Render, `CF-Connecting-IP`. Cloudflare respon 403 a qui la intenta enviar (comprovat el 26/12/2026). `X-Forwarded-For` es pot falsejar. Una IPv6 es compta per /64.

## Què no cobreix
- **Entrar, registrar-se i recuperar la contrasenya.** L'app parla directament amb Firebase, sense passar per aquesta API, i la clau web de Firebase és pública: fer passar el login pel backend no tancaria la porta directa. Hi actuen els [límits de Firebase](https://firebase.google.com/docs/auth/limits) (100 comptes nous per hora i IP). El backend només limita la creació del perfil (`signup`).
- **Fotos alhora.** El límit és per usuari i per temps: quatre usuaris confirmant alhora encara poden omplir la memòria ([MILLORES](../MILLORES.md), «Processar les fotos fora de l'API»).
- **Un atac des de moltes IP**, o de peticions sense token vàlid: ocupa el servidor igualment. Això ho ha d'aturar el proxy del davant.

## Variables
`UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`, `RATE_LIMIT_ENABLED` (per defecte `true`), `RATE_LIMIT_IP_HEADER` (clau de `request.META`; per defecte `HTTP_CF_CONNECTING_IP` a Render i buida a la resta).
