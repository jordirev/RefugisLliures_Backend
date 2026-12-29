# Flux 5 — Propostes de refugi (crear / editar / esborrar) i revisió admin

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

> **Migrat a PostgreSQL (chunk 8).** El domini viu a l'app `apps/proposals` (taula `proposals.refuge_proposals`, disseny [§2.18](../design/postgres-schema.md)). `RefugeProposalController`, `RefugeProposalDAO` (amb les estratègies `Create/Update/DeleteRefugeStrategy`), el mapper, el model, el serializer i les vistes de `api/`, `ConditionService` i el document `coords_refugis` ja no existeixen. Aprovar una proposta **escriu a PostgreSQL** (`refuges`, `refuge_amenities`, `refuge_links`) i el canvi es veu a `/api/refuges/` ([TECH_DEBT R2](../TECH_DEBT.md)).

Els usuaris **no modifiquen refugis directament**: creen una *proposta* que un admin aprova o rebutja. En aprovar-la, el service aplica el canvi al catàleg dins **una sola transacció**.

## Endpoints (`apps/proposals/views.py`, rutes a `apps/proposals/urls.py`, incloses des d'`refugis_lliures/urls.py`)
| Mètode | URL | Vista | Permisos |
|---|---|---|---|
| POST | `/api/refuges-proposals/` | `ProposalCollectionAPIView.post` | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed |
| GET | `/api/refuges-proposals/?status=&refuge-id=` | `ProposalCollectionAPIView.get` | IsAuthenticated + HasProfile + IsNotBlocked + IsFirebaseAdmin |
| GET | `/api/my-refuges-proposals/?status=` | `MyProposalCollectionAPIView.get` | IsAuthenticated + HasProfile (un admin hi veu només les seves) |
| POST | `/api/refuges-proposals/{id}/confirm/` (`{payload?, comment?}`) | `ProposalConfirmAPIView.post` | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed (només l'autor: la resta, 404) |
| POST | `/api/refuges-proposals/{id}/cancel/` | `ProposalCancelAPIView.post` | IsAuthenticated + HasProfile; només el creador |
| DELETE | `/api/refuges-proposals/{id}/` | `ProposalDetailAPIView.delete` | IsAuthenticated + HasProfile; només el creador |
| POST | `/api/refuges-proposals/{id}/approve/` | `ProposalApproveAPIView.post` | IsAuthenticated + HasProfile + IsNotBlocked + IsFirebaseAdmin (pot aprovar la seva) |
| POST | `/api/refuges-proposals/{id}/reject/` (`{reason?}`) | `ProposalRejectAPIView.post` | IsAuthenticated + HasProfile + IsNotBlocked + IsFirebaseAdmin |

Ordre de les comprovacions: permisos (401/403) → validació (400) → existència (404) → estat (409).

Taula `proposals.refuge_proposals` = `{id (uuid v7), refuge_id (FK SET NULL), action(create|update|delete), status(to_check|pending|approved|rejected), payload jsonb, refuge_snapshot jsonb, comment, creator_uid (FK SET NULL), created_at, reviewer_uid (FK SET NULL), reviewed_at, rejection_reason, fields_to_check text[]}`. L'API la serialitza amb les mateixes claus que abans; `reviewer_uid` només surt a la llista d'admin (a la resta, `null`: a l'autor no li cal saber qui l'ha revisada); `creator_uid` NULL surt com a `'unknown'`.

## Diagrama — crear i aprovar

```mermaid
sequenceDiagram
    autonumber
    participant U as Usuari
    participant A as Admin
    participant V as Proposal*APIView
    participant S as CreateProposalSerializer
    participant SV as services (apps/proposals)
    participant DB as PostgreSQL (rol app, RLS)
    participant R as R2

    U->>V: POST /api/refuges-proposals/ {action, refuge_id?, payload?, comment?}
    V->>S: validate (regles per action, llista blanca, límits)
    V->>SV: create_proposal(...)
    alt action = create
        SV->>DB: refugis a <= 500 m amb nom semblant?
        opt n'hi ha
            V-->>U: 409 possible_duplicates (no es desa res)
        end
    else update|delete
        SV->>DB: get_refuge (inexistent → 400), desa refuge_snapshot
    end
    SV->>DB: INSERT proposta (status='pending')
    V-->>U: 201

    A->>V: POST /{id}/approve/
    V->>SV: approve_proposal(id, reviewer_uid)
    SV->>DB: BEGIN; SELECT … FOR UPDATE WHERE status='pending'
    alt no és pendent
        V-->>A: 404 (inexistent) / 409 (ja revisada)
    end
    alt create
        SV->>DB: INSERT refuges + refuge_amenities + refuge_links
    else update
        SV->>DB: UPDATE refuges (només claus enviades) + amenities + links
    else delete
        SV->>DB: rebutja les altres pendents; SELECT refugi FOR UPDATE; torna a rebutjar
        SV->>DB: llegeix claus R2 (system_context)
        SV->>DB: DELETE refuges (cascades de la BD)
        SV->>R: delete_files(claus)
    end
    SV->>DB: UPDATE proposta → approved (fi del savepoint)
    opt delete
        SV->>R: delete_files(miniatures), abans del COMMIT de la petició
    end
    V-->>A: 200
```

## Passos
> Detall: validació i exemples de payload → [deep-dives/refuge-proposals-payload.md](../deep-dives/refuge-proposals-payload.md) · mitjana de condició → [deep-dives/condition-average.md](../deep-dives/condition-average.md) · fer-se admin per revisar → [guides/admin-management.md](../guides/admin-management.md).

1. **Validació** (`CreateProposalSerializer`): `create` requereix payload amb `name` i `coord` i cap `refuge_id`; `update` requereix `refuge_id` + payload; `delete` requereix `refuge_id` i cap payload. Claus del payload ⊂ `ALLOWED_REFUGE_FIELDS`; límits que eviten un 500 en aprovar (D39): `name`/`region`/`departement` ≤ 255, `places` ≤ 2³¹−1, `lat`/`long` en rang i no (0,0), `description` ≤ 20.000 bytes, com a molt 10 enllaços, únics, http(s) i ≤ 2048 bytes, `info_comp` 0/1, `type` del catàleg, `comment` ≤ 4000, `reason` ≤ 2000. Es desen **només les claus enviades**, amb tipus coercits (M9).
2. **Crear** — `services.create_proposal`. `update`/`delete`: `refuge_selectors.get_refuge`; si no existeix, `RefugeNotFound` (400); es desa `refuge_snapshot` (el refugi en forma d'API, sense `visitors` ni mitjans, amb la descripció en l'idioma d'`Accept-Language` de qui proposa). `create`: `find_possible_duplicates` (una consulta, `ST_DWithin` a 500 m + la regla de nom de la cerca: `core.norm_name` + `pg_trgm`/subcadena sobre `name` i `surname`; màxim 20 candidats; calen **les dues** condicions) → si en troba, `PossibleDuplicates` (409) i no es desa res. El `POST` accepta `Idempotency-Key`: reenviar-lo no crea cap duplicat ([flux 13](13-idempotency.md)).
   Amb `complete_missing: true` (l'app l'envia quan qui proposa no ha pogut veure els suggeriments: sense connexió o amb el servidor caigut), si falta el municipi (`region`), la regió (`departement`) o l'altitud, el servidor els omple i la proposta queda **`to_check`** en lloc de `pending` **[FET]**:
   - Municipi i regió: els del refugi més proper a ≤ 5 km (`refuge_selectors.nearest_place`), la mateixa regla que fa servir l'app amb connexió. Si l'usuari n'ha escrit un, l'altre només s'omple quan el veí hi coincideix (a prop d'una frontera no es barregen).
   - Altitud: `refuges.elevation` (Open-Elevation, després Open-Meteo), només amb les coordenades. Si falla, no en té o és fora de 0–8848, queda buida: la proposta no es perd i l'autor la pot escriure.
   - `fields_to_check` diu quins faltaven (omplerts o no), perquè l'app els destaqui; `[]` a la resta de propostes.
   - Mai se substitueix el que ha escrit l'usuari. L'autor rep l'avís `PROPOSAL_TO_CHECK`.
   - **Confirmar** (`services.confirm_proposal`): fila pròpia `FOR UPDATE` amb `system_context()` (la RLS no deixa fer `UPDATE` a l'autor), aplica els canvis i passa a `pending`. L'autor pot canviar qualsevol camp del `payload` (les mateixes regles que en crear; el que no s'envia es queda igual) i el `comment`. Si canvia el nom o el punt, es tornen a buscar duplicats (409 `possible_duplicates`, i continua `to_check`). És l'únic cop: després, 409 `proposal_already_confirmed`.
   - Mentre és `to_check`, els admins no la veuen a la llista i aprovar o rebutjar dona 404.
   - Si l'autor no la revisa, `python manage.py release_unchecked_proposals` (workflow diari) la passa a `pending` al cap de `CHECK_PERIOD` (7 dies).
3. **Llistar** — `selectors.list_proposals` (una consulta, `created_at DESC, id DESC`; sense cache). La RLS filtra: cadascú veu les seves, l'admin totes; `my-refuges-proposals` afegeix `creator_uid = actor`.
4. **Aprovar** — `services.approve_proposal`, tot dins `transaction.atomic`:
   - `_lock_pending`: `SELECT … FOR UPDATE … WHERE status = 'pending'`; si no hi és, 404 (inexistent / ID no UUID) o 409 (ja aprovada/rebutjada). La doble aprovació és impossible a la BD ([TECH_DEBT C2](../TECH_DEBT.md)).
   - `create`: `Refuge.objects.create` + fila d'amenities (12 indicadors) + enllaços; `modified_at` = data de Madrid del `created_at` de la proposta; `condition` present inicialitza la mitjana (`n=1`, `condition_reset_at`).
   - `update`: només s'escriuen les claus enviades (`description: null` → `''`; una `description` nova deixa pendents totes les traduccions, que eren del text anterior; `region`/`departement` `''` → NULL); `info_comp` (els absents → `false`) i `links` arriben sencers, però només se n'aplica el que canvia respecte de `refuge_snapshot`, el refugi que veia l'autor: el que una altra proposta hagi canviat entremig es conserva; `condition` present **reinicia** la mitjana (§2.9), absent/`null` no la toca.
   - `delete`: rebutja les altres pendents del refugi (`rejection_reason = 'refuge has been deleted'`), bloqueja el refugi `FOR UPDATE` (espera les propostes i els mitjans que s'hi estiguin inserint i atura els nous), torna a rebutjar les pendents que han arribat entremig ([TECH_DEBT PR9](../TECH_DEBT.md)), llegeix les claus d'R2 de **tots** els mitjans amb `system_context()`, fa **un sol `DELETE`** del refugi (la BD cascadeja experiències, mitjans, dubtes, reformes, visites… i posa `refuge_id = NULL` a les propostes) i esborra els fitxers d'R2; si R2 falla, `MediaStorageError` → 500 i es desfà tot. Les miniatures s'esborren fora del *savepoint* de l'aprovació, abans del `COMMIT` de la petició (si fallen, només queden fitxers orfes; [TECH_DEBT PR5](../TECH_DEBT.md)).
   - Un enllaç del payload que ja és d'un altre refugi (PK de `refuge_links`) → `LinkAlreadyUsed` (409) i tot desfet: la proposta continua pendent.
   - L'escriptura del catàleg la fa el rol `app` amb la RLS `{ADM} OR {SYS}` de `refuges`, `refuge_amenities` i `refuge_links` (migració `proposals.0001`).
5. **Rebutjar** — `services.reject_proposal`: mateix bloqueig; sense motiu `rejection_reason` queda NULL.
6. **Cancel·lar** (sense revisar) — `services.cancel_proposal`: bloqueja la fila `FOR UPDATE` i l'esborra de debò; ningú no l'havia revisada i no porta fitxers. Si un admin la revisa alhora, guanya qui bloqueja primer: 409 per a l'autor o 404 per a l'admin.
7. **Eliminar de la llista** (només rebutjada) — `services.remove_proposal`: no esborra la fila, la **desvincula** (`creator_uid` i `comment` a NULL, igual que en eliminar el compte), així es conserva el registre de què es va proposar i qui ho va revisar. Una d'aprovada no es pot cancel·lar ni eliminar (decisió del PO): 409.

Cancel·lar i eliminar no demanen `IsNotBlocked` ni `IsAgeConfirmed` (tothom pot retirar les seves propostes) ni avisen ningú. Són dues rutes perquè una cancel·lació que arriba tard no es confongui amb una eliminació.

Aprovar o rebutjar envia una notificació a qui ha fet la proposta ([flux 16](16-push-notifications.md)).

## Errors
| Cas | HTTP | Cos |
|---|---|---|
| Validació (acció, payload, `reason`) | 400 | `{"error":"Invalid data","details":{...}}` |
| Filtre `status` invàlid | 400 | `{"error":"Invalid status filter: x. Must be 'to_check', 'pending', 'approved', or 'rejected'"}` |
| `update`/`delete` d'un refugi inexistent (o ID no UUID) | 400 | `{"error":"Refuge does not exists"}` |
| Sense perfil / bloquejat / edat no confirmada / no admin | 403 | `profile_required` / `user_blocked` / `age_not_confirmed` / el 403 d'`IsFirebaseAdmin` |
| Confirmar una proposta que no és `to_check` | 409 | `{"error":"proposal_already_confirmed","code":"proposal_already_confirmed","message":"…"}` |
| Proposta inexistent (o ID no UUID); cancel·lar o eliminar la d'un altre | 404 | `{"error":"Proposal not found","code":"proposal_not_found"}` |
| Eliminar una proposta sense revisar | 409 | `{"error":"Proposal is still pending","code":"proposal_pending"}` |
| Aprovar, rebutjar o cancel·lar una d'aprovada/rebutjada; eliminar una d'aprovada | 409 | `{"error":"Proposal is already approved"}` (o `rejected`) |
| `create` amb possibles duplicats | 409 | `{"error":"possible_duplicates","code":"possible_duplicates","message":"Hi ha refugis a menys de 500 m amb un nom semblant. Comprova que no sigui el mateix.","possible_duplicates":[{"id","name","distance_m"}]}` |
| Aprovar amb un enllaç que ja és d'un altre refugi | 409 | `{"error":"A link of the proposal already belongs to another refuge","code":"link_already_used","message":"…"}` |
| Aprovar quan el refugi ja no existeix (cursa improbable, TECH_DEBT PR9) | 409 | `{"error":"The refuge of the proposal no longer exists","code":"refuge_not_found","message":"…"}` |
| BD / R2 caiguts | 500 | `{"error","error_id"}` (`server_error`) |

El frontend ha de gestionar el 409 `possible_duplicates` (mostrar els candidats `id`/`name`/`distance_m` perquè l'usuari comprovi que no és el mateix refugi). Cal adaptar-lo (decisió del PO, 28/10).

## Gotchas i notes
- **Esborrat d'usuari**: les propostes es conserven (historial) amb `creator_uid`/`reviewer_uid` NULL (FK `SET NULL`; l'API torna `'unknown'`), però el `comment` s'anul·la (RGPD, decisió del PO 28/10) a `accounts.services.delete_user`. Vegeu [deep-dives/user-deletion.md](../deep-dives/user-deletion.md).
- Aprovar un `delete` no tracta cap dada pel seu compte: visites, preferits, visitats, reformes, dubtes i experiències cauen per les FK `ON DELETE CASCADE` del refugi.
- Els fitxers d'intents de pujada pendents d'un refugi esborrat cauen per cascada a la BD però no s'esborren d'R2 ([TECH_DEBT PR5](../TECH_DEBT.md)).
- Duplicats només contra refugis existents: dues propostes `create` pendents no es comparen entre elles ([TECH_DEBT PR6](../TECH_DEBT.md)).
- Els límits i els `CHECK` de `jsonb` del payload viuen alhora al serializer i a la migració (GOTCHAS #5): si en toques un, toca l'altre.
- Pitfalls d'implementació: [GOTCHAS #76–82](../GOTCHAS.md).
