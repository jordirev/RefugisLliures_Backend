# Flux 6 — Visites planificades i procés diari

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

> **Migrat a PostgreSQL (chunk 4).** Les visites viuen a `apps/visits` (schema `activity`); ja no hi ha `RefugeVisitController`, `RefugeVisitDAO`, mapper, dataclass, serializer legacy ni cache Redis de visites. Els refugis es comproven amb `apps.refuges.selectors` (no amb el `RefugiLliureDAO` legacy): un `refuge_id` que no és un UUID existent (p. ex. un ID antic de Firestore) dona 404 **[FET]**.

Un usuari indica que anirà a un refugi en una data (amb `num_visitors`). Una visita existeix mentre hi ha algú apuntat. Cada nit, un procés converteix les visites d'ahir en «refugis visitats» (`users.user_visited_refuges`) i purga les antigues.

## Endpoints (`apps/visits/urls.py`, `apps/visits/views.py`)
S'inclouen des d'`refugis_lliures/urls.py` a l'arrel de l'API (`path('', include('apps.visits.urls'))`), amb els mateixos paths i `name=` d'abans **[FET]**.

| Mètode | URL | Vista | Permisos | Body |
|---|---|---|---|---|
| GET | `/api/refuges/{refuge_id}/visits/` | `RefugeVisitsAPIView` | IsAuthenticated + HasProfile | — |
| POST | `/api/refuges/{refuge_id}/visits/{YYYY-MM-DD}/` | `RefugeVisitDetailAPIView.post` | IsAuthenticated + HasProfile + **IsNotBlocked + IsAgeConfirmed** | `{num_visitors: 1–100}` |
| PATCH | idem | `.patch` | idem POST | `{num_visitors: 1–100}` |
| DELETE | idem | `.delete` | IsAuthenticated + HasProfile (sense bloqueig ni edat: RGPD) | — |
| GET | `/api/users/{uid}/visits/` | `UserVisitsAPIView` | IsAuthenticated + HasProfile + IsSameUser | — |

- Decisió del PO (26/10): `ContentWritePermissionsMixin` (`apps/auth/permissions.py`) afegeix `IsNotBlocked` i `IsAgeConfirmed` només a POST/PUT/PATCH, després de `HasProfile` (GOTCHAS #15). Un usuari bloquejat o sense edat confirmada pot llegir i esborrar la seva visita **[FET]**.
- L'UID sempre surt del token: només es pot actuar sobre la pròpia participació. A `/users/{uid}/visits/` `IsSameUser` dona 403 si l'`uid` de la URL no és el del token **[FET]**.
- El middleware exclou `/api/refuges/` per prefix: la protecció és només de `permission_classes` (GOTCHAS #2).

## Model de dades (`apps/visits/models.py`, migració `0003_single_participants_table`)
| Objecte | Contingut | Notes |
|---|---|---|
| `activity.visit_participants` | PK composta `(refuge_id, visit_date, user_uid)`, `num_visitors` (`CHECK >= 1`), `created_at` | índexs `(user_uid) INCLUDE (refuge_id, visit_date, num_visitors)` i `(visit_date)` |
| vista `activity.refuge_visit_totals` | `refuge_id`, `visit_date`, `total_visitors = sum(num_visitors)` | model `VisitTotal` (`managed=False`) |

- **Una visita no té taula pròpia**: són les files amb el mateix refugi i data. Quan se'n va l'últim (o s'esborra el seu compte), deixa d'existir, sense cap trigger ni bloqueig ([GOTCHAS #93](../GOTCHAS.md)) **[FET]**.
- FK reals per `RunSQL` amb `ON DELETE CASCADE` (refugi i usuari); els `ForeignKey` de Django són `DO_NOTHING` + `db_constraint=False` **[FET]**.
- **RLS**: cada usuari només veu, crea, canvia i esborra la seva fila; l'admin només llegeix; el sistema tot. De la seva fila, `app` només en pot canviar `num_visitors` (grant de columna) **[FET]**.
- **Total sota RLS**: el total **no es desa** ni es calcula amb un `Sum` sobre els participants (la RLS només deixa veure la fila pròpia i el total quedaria mutilat). Surt de la vista `refuge_visit_totals`, que corre amb els privilegis del propietari (sense `security_invoker`, intencionat: només exposa refugi, data i suma, i només si hi ha un usuari o el sistema) ([GOTCHAS #63](../GOTCHAS.md), [TECH_DEBT R13](../TECH_DEBT.md)) **[FET]**.

## Privacitat i forma JSON
Les respostes **mai** exposen participants ni UIDs d'altres usuaris. Cada visita és un `VisitSummary` serialitzat per `RefugeVisitListSerializer` com `{date: 'YYYY-MM-DD', refuge_id (UUID), total_visitors, is_visitor, num_visitors}`; `is_visitor`/`num_visitors` són els de l'usuari del token (`num_visitors = 0` si no hi és). `refuge_id` hi és a **tots** els elements (D27) **[FET]**.

- `GET /refuges/{id}/visits/` → `{result: [...]}`: visites amb `visit_date >= avui` (Madrid, `get_madrid_today()`), ordre ascendent; `total_visitors` és sempre >= 1.
- `GET /users/{uid}/visits/` → `{result: [...]}`: totes les visites on participa l'usuari (passades i futures), ordre `(visit_date DESC, refuge_id)`.
- POST → 201 `{message: 'Visita creada correctament', visit}`; PATCH → 200 `{message: 'Visita actualitzada correctament', visit}`; DELETE → 200 `{message: 'Visitant eliminat correctament'}` (no 204).
- Una consulta per cas d'ús (sense N+1, sense cache): `selectors.list_refuge_visits`, `list_user_visits`, `get_visit` (`apps/visits/selectors.py`) **[FET]**.

## Diagrama — registrar visita

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant V as RefugeVisitDetailAPIView.post
    participant S as services.create_visit
    participant R as refuges.selectors
    participant DB as PostgreSQL (activity)

    C->>V: POST /api/refuges/{rid}/visits/{date}/ {num_visitors}
    V->>V: permisos (HasProfile, IsNotBlocked, IsAgeConfirmed) + serializer (1-100)
    V->>S: create_visit(uid, rid, date, n)
    S->>R: parse_uuid + refuge_exists (404 si no)
    S->>S: data estricta YYYY-MM-DD (400) i >= avui Madrid (400)
    S->>DB: INSERT visit_participants ON CONFLICT (refuge_id, visit_date, user_uid) DO NOTHING
    alt rowcount == 0
        V-->>C: 400 «Ja estàs registrat a aquesta visita»
    else
        S->>DB: get_visit (total via refuge_visit_totals)
        V-->>C: 201 {message, visit:{date, refuge_id, total_visitors, is_visitor, num_visitors}}
    end
```

## Diagrama — procés diari

```mermaid
sequenceDiagram
    autonumber
    participant GH as GitHub Actions (cron 0 3 * * *)
    participant CMD as manage.py process_yesterday_visits
    participant S as apps.visits.services
    participant DB as PostgreSQL (system_context)

    GH->>CMD: python manage.py process_yesterday_visits (PRODUCTION=true)
    CMD->>S: process_yesterday_visits()
    S->>DB: INSERT users.user_visited_refuges SELECT ... ON CONFLICT DO UPDATE visited_on (visites d'ahir)
    CMD->>S: purge_old_visits()
    S->>DB: DELETE visites amb data < avui - 12 mesos
    CMD-->>GH: estadístiques (o CommandError, codi != 0)
```

## Passos
- **Crear** (`services.create_visit`): ordre de comprovacions: refugi (404) → format de data (400) → data passada (400; avui és vàlid) → data a més de 12 mesos vista (400) → ja registrat (400). És un sol `INSERT ... ON CONFLICT DO NOTHING`; `rowcount == 0` vol dir que ja hi era (M4). Les FK diferides es comproven a l'acte (`fk_checked_now`): si el refugi s'esborra entremig, també és un 404 i no un 500 al `COMMIT` ([GOTCHAS #73](../GOTCHAS.md)) **[FET]**.
- **Editar** (`update_visit`): només canvia `num_visitors` de la fila pròpia; **no** comprova la data (comportament de sempre). `num_visitors` mai pot ser 0 (serializer 1–100 i `CHECK >= 1`): «sortir» és sempre el DELETE **[FET]**.
- **Sortir** (`remove_visitor`): esborra la fila pròpia (200 `Visitant eliminat correctament`). Si era l'última, una crida posterior sobre aquella data dona 404 `Visita no trobada` **[FET]**.
- **404 o 400** (editar i sortir): si no s'ha tocat cap fila, `selectors.visit_exists` mira a la vista si hi ha algú més apuntat: si n'hi ha, 400 `No estàs registrat a aquesta visita`; si no, 404. A la taula no es pot mirar: la RLS amaga les files dels altres **[FET]**.
- **Data estricta**: la URL ha de ser exactament `YYYY-MM-DD` (regex + `date.fromisoformat`); altres formats que Python podria acceptar (`20261026`, amb hora...) es rebutgen **[FET]**.
- **Procés diari** (`process_yesterday_visits`, `apps/visits/management/commands/`): «ahir» sempre amb `get_madrid_today()`, mai al SQL (GOTCHAS #60). Set-based i amb un nombre constant de consultes: una `INSERT ... SELECT ... ON CONFLICT (user_uid, refuge_id) DO UPDATE` a `users.user_visited_refuges` (idempotent, conserva el `created_at` i deixa a `visited_on` el dia més recent). Amb `--date YYYY-MM-DD` processa un altre dia passat. Les visites **no** s'esborren: les purga `purge_old_visits` quan tenen més de 12 mesos (§8.3, decisió 13; el dia es retalla a l'últim del mes, 29/02 → 28/02). Va tot dins `system_context()` **[FET]**.
- **Estadístiques impreses**: `Visites processades` i `Refugis actualitzats` (visites d'ahir: sempre el mateix nombre), `Total visitants afegits` (participants d'aquestes visites) i `Visites antigues purgades` **[FET]**.
- **Errors del job (D28)**: si el procés o la purga fallen, la comanda fa `raise CommandError(...)` amb un missatge fix (la traça va al log) i surt amb **codi ≠ 0**; abans imprimia l'error i sortia amb 0, i el job de GitHub Actions quedava en verd **[FET]**.
- Com executar-lo (Actions, manual): [guides/daily-visits-process.md](../guides/daily-visits-process.md).
- Planificació real: `.github/workflows/process-visits.yml` (cron `0 3 * * *` UTC, `PRODUCTION='true'`; crida la comanda igual que abans, sense canvis al workflow, D29). **[FET]**
- **Esborrat d'usuari**: el pas «visites» de Firestore ha desaparegut; `DELETE FROM users.users` cascadeja les files de `visit_participants` i el total (vista) es recalcula sol (M3 resolt) **[FET]**. Vegeu [user-deletion](../deep-dives/user-deletion.md).

## Errors
| Cas | HTTP | Missatge |
|---|---|---|
| Refugi no trobat o ID no UUID (GET llistat, POST) | 404 | `Refugi amb ID {id} no trobat` |
| Visita o refugi no trobats (PATCH; data invàlida inclosa) | 404 | `Visita o refugi no trobat` |
| Visita no trobada (DELETE; data invàlida inclosa) | 404 | `Visita no trobada` |
| Data amb format invàlid (POST) | 400 | `Format de data invàlid. Utilitza YYYY-MM-DD` |
| Data passada (POST) | 400 | `La data de la visita ha de ser igual o posterior a avui` |
| Data a més de 12 mesos vista (POST, D36) | 400 | `La data de la visita no pot ser a més de 12 mesos vista` |
| Ja registrat (POST) | 400 | `Ja estàs registrat a aquesta visita` |
| No registrat (PATCH, DELETE) | 400 | `No estàs registrat a aquesta visita` |
| `num_visitors` fora de 1–100 o absent | 400 | errors del serializer |
| Sense autenticar | 401 | — |
| Perfil inexistent, usuari bloquejat o edat no confirmada (POST/PATCH), `uid` URL ≠ token | 403 | — |
| Altres | 500 | `{error, error_id}` amb missatge fix (`server_error`, mai `str(e)`) |

## Gotchas i bugs
- Els bugs antics del flux (duplicats per carrera, lost updates de `visitors`, `total_visitors` decrementat en 1 en esborrar usuari, scan de la col·lecció per usuari, visites processades que no s'esborraven) estan resolts amb el disseny relacional ([TECH_DEBT M3, M4, B5](../TECH_DEBT.md)).
- Una visita és el conjunt de files dels qui hi van; no li busquis cap `id` ([GOTCHAS #93](../GOTCHAS.md)).
- El total només és correcte llegit de la vista; no el calculis mai amb un `Sum` sobre `VisitParticipant` des d'un usuari ([GOTCHAS #63](../GOTCHAS.md)).
- La data de la URL és estricta; PATCH/DELETE amb data invàlida donen 404 i POST 400 ([GOTCHAS #64](../GOTCHAS.md)).
- El workflow `process-visits.yml` declara `DATABASE_URL_APP`, però el secret de GitHub no es crea de moment (ajornat pel PO, D29): mentre no hi sigui, el job no pot escriure a Neon ([TECH_DEBT U3](../TECH_DEBT.md)) **[FET sobre el workflow; NO VERIFICAT l'estat del secret]**.
- El workflow no defineix `REDIS_URL`, però ja no importa: les visites no usen cache.
