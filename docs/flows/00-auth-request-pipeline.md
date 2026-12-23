# Flux 0 — Pipeline d'autenticació d'una petició

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Aplica a **totes** les peticions. El client obté un ID token de Firebase Auth i l'envia com `Authorization: Bearer <idToken>`.

## Peces
| Peça | Fitxer |
|---|---|
| Middleware Django | `apps/auth/middleware.py` (registrat a `refugis_lliures/settings.py`) |
| Límit del cos (1 MB) | `apps/core/middleware.py` (`RequestBodyLimitMiddleware`, abans del d'auth) |
| Autenticació DRF | `apps/auth/authentication.py` (`REST_FRAMEWORK.DEFAULT_AUTHENTICATION_CLASSES`, `refugis_lliures/settings.py`) |
| Permisos | `apps/auth/permissions.py` + `rest_framework.permissions.IsAuthenticated` |
| Hook de RLS (context per transacció) | `apps/core/rls_hook.py` (instal·lat a `CoreConfig.ready`, `apps/core/apps.py`) → `apps/core/rls.py: apply_context` |
| Middleware d'errors del health | `apps/health/middleware.py` (`HealthDatabaseErrorMiddleware`, registrat després del d'auth) |
| Inicialització Firebase Admin | `apps/auth/apps.py` (`FirebaseAuthConfig.ready`) → `apps/auth/firebase_config.py` (inclou el mode Firebase Auth Emulator) |

## Diagrama

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant MW as FirebaseAuthenticationMiddleware
    participant FA as firebase_admin.auth
    participant DRF as FirebaseAuthentication (DRF)
    participant DB as Postgres (rol app)
    participant P as permission_classes
    participant V as View

    C->>MW: HTTP request (+ Authorization?)
    alt sense header i path exclòs (/api/health/, /api/refuges/*, /swagger*, /redoc/)
        MW-->>DRF: continua sense usuari
    else sense header i path NO exclòs
        MW-->>C: 401 {error:"No autenticat", message}
    else header no "Bearer x"
        alt path exclòs
            MW-->>DRF: continua sense usuari
        else
            MW-->>C: 401 "Format de token invàlid"
        end
    else Bearer token
        MW->>FA: verify_id_token(token)
        alt vàlid
            FA-->>MW: decoded claims
            opt role == 'admin'
                MW->>FA: verify_id_token(token, check_revoked=True)
                Note over MW,FA: revocat, deshabilitat o error: 401
            end
            MW->>MW: request.user_uid, user_claims, firebase_user, user=FirebaseUser
        else expirat / invàlid / error
            MW-->>C: 401 (també en paths exclosos)
        end
    end
    MW->>DRF: authenticate(request)
    DRF->>DRF: usuari del middleware, o 401 si hi ha un header no verificat (mai verifica)
    DRF->>DB: set_config('app.uid', 'app.is_admin', 'app.is_system'='false') local a la transacció (ATOMIC_REQUESTS)
    DRF->>P: has_permission(request, view)
    alt denegat
        P-->>C: 401/403
    else permès
        P->>V: get/post/patch/delete
        Note over V: has_object_permission MAI es crida (APIView sense check_object_permissions)
    end
```

## Passos
0. **Mida del cos** — abans de l'autenticació, `RequestBodyLimitMiddleware` (`apps/core/middleware.py`) respon 413 si el cos passa d'1 MB o no declara la mida (GOTCHAS #97) **[FET]**.
1. **Exclusió per prefix** — `EXCLUDED_PATHS` (`apps/auth/middleware.py`) es compara amb `path.startswith`. `/api/refuges/` inclou media, visits i renovations d'un refugi (`/api/refuges/<id>/renovations/`; `/api/renovations/…` no hi cau) **[FET]**.
2. **Verificació** — `auth.verify_id_token(token)`. Si el token porta `role == 'admin'`, es torna a verificar amb `check_revoked=True` (una crida a Firebase per petició, màxim 5 s per operació): un admin retirat, revocat o deshabilitat rep 401 a l'instant, també a les rutes públiques. Si la comprovació falla (xarxa, compte inexistent), 401: mai es dona el rol sense comprovar-lo. Els tokens d'usuaris normals no fan cap crida i continuen valent fins que caduquen (≈1 h) **[FET]**.
3. **Atributs a la request**: `request.firebase_user` (claims), `request.user_uid`, `request.user_claims` (= tot el token decodificat, inclosos custom claims), `request.user` (objecte `FirebaseUser` amb `uid`, `claims`, `is_authenticated=True`).
4. **DRF** — `FirebaseAuthentication.authenticate` (`apps/auth/authentication.py`) retorna el `FirebaseUser` a partir d'aquests atributs; si no hi són i hi ha header (mal format en una ruta exclosa), 401 «Format del token invàlid». No verifica mai cap token.
5. **Permisos** — el default és `IsAuthenticated` (`REST_FRAMEWORK` a `refugis_lliures/settings.py`). Els que realment actuen:
   - `IsAuthenticated` (DRF)
   - `IsSameUser` — `kwargs['uid'] == request.user.uid`; sense `uid` a la URL, denega (`apps/auth/permissions.py`)
   - `IsFirebaseAdmin` — `is_firebase_admin(request)`, amb la mateixa regla que la RLS: `apps.core.rls_hook.is_admin_claims` i compte no bloquejat. A la llista de permisos va després d'`IsNotBlocked`, que és qui dona el 403 `user_blocked` **[FET]**
   - (`IsMediaUploader` s'ha eliminat al chunk 2: la propietat del mitjà es comprova a `apps/refuges/services.py: delete_media`)
6. **Context de RLS (hook)** **[FET]** — `CoreConfig.ready()` crida `rls_hook.install()`, que embolcalla `APIView.perform_authentication`: just **després** d'autenticar i **abans** de `check_permissions` (DRF crida `perform_authentication` → `check_permissions` a `initial()`), executa **una sola** sentència `SELECT set_config('app.uid', …, true), set_config('app.is_admin', …, true), set_config('app.is_system', 'false', true)` a la connexió `default`. Aplica a **totes** les vistes DRF (`APIView` i `@api_view`, incloses les de cache i les públiques; en una petició anònima `app.uid=''`).
   - `app.uid` = UID de l'usuari autenticat pel token verificat (`request.user.uid`; si la vista no autentica per DRF, `request.user_uid` del middleware). **Mai** d'una capçalera, query o cos.
   - `app.is_admin` = `true` només si els claims verificats tenen exactament `role == 'admin'` (`is_admin_claims`) i el compte no està bloquejat per moderació; si no, `false`. Hi ha camps que només filtra la RLS (el `group_link` d'una reforma): per a un admin, el hook llegeix la seva fila (1 consulta, que després reutilitzen els permisos) i, si està bloquejat, torna a fixar el context sense el rol **[FET]**.
   - `app.is_system` es reinicia sempre a `false`; només `system_context()` el posa a `true` en blocs revisats.
   - El `true` de `set_config` el fa **local a la transacció** d'`ATOMIC_REQUESTS`: mor al `COMMIT`/`ROLLBACK` i no es filtra a una altra petició quan el pooler de Neon (PgBouncer, mode transacció) reutilitza la connexió. Les polítiques RLS (chunks següents) llegeixen aquest context amb `core.uid()`, `core.is_admin()` i `core.is_system()`.
   - Si el hook s'executa **fora d'una transacció** (`@transaction.non_atomic_requests` o `ATOMIC_REQUESTS` desactivat). Cas real: `UserDetailAPIView` és `non_atomic_requests` (D42); el seu `dispatch` embolcalla GET/PATCH en `transaction.atomic()`, de manera que el hook s'hi executa **dins** d'una transacció, mentre que el `DELETE` es declara fora del hook (`skip_rls_hook(request)` retorna `True` per a `DELETE`: el hook se salta, sense avís ni `set_config` inútil) i `delete_user` fixa el seu propi context amb `rls_context(uid)` dins la seva transacció. Els permisos del DELETE (`IsAuthenticated` + `IsSameUser`) no consulten la BD. Qualsevol vista pot optar-hi definint `skip_rls_hook`; ha de fixar el seu context ella mateixa, el `set_config(..., true)` moriria en la mateixa sentència: la vista queda sense context (la RLS ho denega tot, *fail-closed*) i el hook fa un `logger.warning` (`Hook de RLS: la petició <path> no s'executa dins d'una transacció...`) perquè no sigui un error silenciós **[FET]**.
   - Una vista que sobreescrigui `perform_authentication` sense cridar el pare **se saltaria el hook** (cap vista ho fa avui) **[INFERÈNCIA]**.
7. **`HealthDatabaseErrorMiddleware`** **[FET]** — amb `ATOMIC_REQUESTS`, si Postgres és inabastable la petició falla en obrir la transacció, abans d'arribar a la vista. El middleware (`process_exception`) converteix això en un 503 `{status:'unhealthy', database:false, …}` **només a `/api/health/`**; a la resta de rutes l'error de BD segueix el camí normal (500). Vegeu [flux 11](11-admin-cache-health.md).
8. **Inicialització de Firebase** — a `FirebaseAuthConfig.ready()` (`apps/auth/apps.py`); en tests (`pytest` importat o `TESTING=true`) no s'inicialitza (`apps/auth/firebase_config.py:15-17,92-94`). Amb `FIREBASE_AUTH_EMULATOR_HOST` s'inicialitza sense credencials contra el Firebase Auth Emulator (mai en producció): [integrations/firebase-auth.md](../integrations/firebase-auth.md).

## Errors
| Cas | Resposta |
|---|---|
| Sense token en ruta privada | 401 `{"error":"No autenticat","message":"Token d'autenticació no proporcionat"}` |
| Token expirat | 401 `"Token expirat"` |
| Cos de més d'1 MB, o POST, PUT o PATCH amb `Transfer-Encoding: chunked` | 413 `{error: "Petició massa gran", message}` |
| Token invàlid | 401 `"Token invàlid"`; al log només el tipus d'error (el text porta camps d'un token sense verificar) **[FET]** |
| Token d'admin revocat o compte d'admin deshabilitat | 401 `"Token revocat"` |
| Altre error | 401 `"Error verificant el token"` **sense** el text de l'excepció (el detall — configuració, certificats, xarxa — no es retorna al client); al log només el tipus d'excepció **[FET]** |
| Permís denegat | 403 (DRF) |

## Guies
Com obtenir i enviar el token des del client, cURL o Swagger: [guides/client-auth-usage.md](../guides/client-auth-usage.md).

## Gotchas
- Un token caducat a `GET /api/refuges/` (públic) retorna **401** en lloc de servir la resposta anònima **[FET]**.
- `has_object_permission` no s'executa mai → vegeu [GOTCHAS.md](../GOTCHAS.md) #1.
- El middleware ja **no registra l'UID** en verificar un token (log `debug` sense identificadors personals) ni retorna `str(e)` en el 401 d'error inesperat **[FET]**.
- `request.user_uid` és la font de veritat de l'identitat a vistes i services; mai s'agafa l'UID del body. El mateix val per a la RLS: l'UID i el flag d'admin del context de Postgres surten només del token verificat.
- Fora de les peticions HTTP (comandes com `process_yesterday_visits`, jobs, shell) **no hi ha hook**: el context s'ha de fixar amb `rls_context()` / `system_context()` (`apps/core/rls.py`); sense context `core.uid()` és `NULL` i `is_admin`/`is_system` són `false` **[FET sobre les funcions; INFERÈNCIA sobre l'efecte a les polítiques futures]**.

## Permisos basats en l'usuari de PostgreSQL (chunk 3) [FET]
Després de `IsAuthenticated`, tot endpoint autenticat (llevat de `POST /users/`) afegeix **`HasProfile`** (403 `{error:'profile_required'}` si no hi ha fila a `users.users`) i, segons l'endpoint, `IsNotBlocked` (403 `user_blocked`) i `IsAgeConfirmed` (403 `age_not_confirmed`). Ordre: `IsAuthenticated, HasProfile, IsNotBlocked, IsAgeConfirmed, …`, així que un usuari sense perfil rep sempre `profile_required` i mai `age_not_confirmed`. Els tres llegeixen `users.users` amb una sola consulta per petició (cau a l'objecte `request`; sense Redis) amb el context de RLS que ha posat el hook. Vegeu [flux 12](12-media-moderation.md#permisos-apipermissionspy) i [flux 1](01-user-profile.md).
