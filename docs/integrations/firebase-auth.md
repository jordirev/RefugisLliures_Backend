# Integració — Firebase Admin SDK / Firebase Auth

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

## Què fa
- Verifica els **ID tokens** que envia el client (`Authorization: Bearer`).
- Llegeix els **custom claims** per decidir qui és admin (`role == 'admin'`).
- Gestiona els claims d'admin amb un script local.
- **No** crea comptes d'Auth (els crea el client). **Sí que els esborra**: `apps.accounts.services.delete_user` crida `auth.delete_user(uid)` com a últim pas de `DELETE /users/{uid}/`, **després del `COMMIT`** de l'esborrat de dades (D42; `UserNotFoundError` = èxit; si falla, 500 i el client reintenta el `DELETE`, que dóna 204), i `create_user` crida `auth.get_user(uid)` per rebutjar (401 `account_not_found`) un `POST /users/` amb el token d'un compte ja esborrat (U7) **[FET]**. Als tests, el `conftest.py` arrel mocka totes dues crides (fixture autouse `firebase_accounts`).

## Fitxers
| Fitxer | Rol |
|---|---|
| `apps/core/apps.py`, `apps/auth/apps.py` | `CoreConfig.ready()` instal·la el hook de RLS (`apps/core/rls_hook.py`); `FirebaseAuthConfig.ready()` crida `initialize_firebase()` en arrencar Django |
| `apps/auth/firebase_config.py` | Inicialització per entorn |
| `apps/auth/middleware.py` | `auth.verify_id_token` per petició |
| `apps/auth/authentication.py` | `FirebaseUser` i classe d'autenticació DRF (passa a DRF l'usuari verificat pel middleware; no verifica cap token) |
| `apps/core/rls_hook.py` | Llegeix `uid` i `role == 'admin'` de la identitat verificada i fixa el context de RLS a la transacció ([flux 00](../flows/00-auth-request-pipeline.md)) |
| `apps/auth/permissions.py` | `is_firebase_admin`, `IsFirebaseAdmin` |
| `scripts/manage_admins.py` | Afegir/treure/consultar/llistar admins via custom claims |

## Inicialització (`apps/auth/firebase_config.py`)
| Entorn (detecció) | Credencials |
|---|---|
| Tests: `'pytest' in sys.modules` o `TESTING=true` | **No s'inicialitza** |
| **Firebase Auth Emulator**: `FIREBASE_AUTH_EMULATOR_HOST` definida (té prioritat, excepte tests) | Cap credencial: només un `projectId` (vegeu «Firebase Auth Emulator») |
| La resta (dev, producció, CI, scripts) | JSON a `FIREBASE_SERVICE_ACCOUNT_KEY`, via `settings` (`decouple`): variable d'entorn real o `env/.env.<entorn>` |

Només hi ha un camí amb credencials **[FET]**: ja no hi ha ruta «local» amb el fitxer fix `env/firebase-service-account.json` ni `GOOGLE_APPLICATION_CREDENTIALS`; dev i producció només difereixen en quin `env/.env.*` carrega `settings.py` (`PRODUCTION`/`RENDER`). Per això `PRODUCTION=true python manage.py migrate` i `PRODUCTION=true python scripts/manage_admins.py …` funcionen des de l'ordinador amb el service account de producció a `env/.env.production`. `firebase-admin` s'usa només per a Auth (verificar tokens, usuaris, claims) **[FET]**.

Variables (només noms): `FIREBASE_SERVICE_ACCOUNT_KEY`, `RENDER`, `PRODUCTION`, `TESTING`, `FIREBASE_AUTH_EMULATOR_HOST`. Detall: [guides/firebase-credentials.md](../guides/firebase-credentials.md).

## Firebase Auth Emulator (e2e locals) [FET]
- Amb `FIREBASE_AUTH_EMULATOR_HOST` (p. ex. `localhost:9099`) `initialize_firebase()` crida `firebase_admin.initialize_app(options={'projectId': ...})` **sense service account** (`_initialize_firebase_emulator`, `apps/auth/firebase_config.py`). El `projectId` ve de `GCLOUD_PROJECT`, si no de `GOOGLE_CLOUD_PROJECT`, si no `demo-refugis-lliures`. L'SDK detecta la variable i verifica els tokens contra l'emulador (sense signatura).
- **Guarda (`_initialize_firebase_emulator`)** **[FET]**: l'emulador accepta tokens sense signatura (qui en controli el host pot fer-se passar per qualsevol usuari, admin inclòs), així que `initialize_firebase()` **llança `ValueError` i Django no arrenca** (`FirebaseAuthConfig.ready`) si:
  - s'executa en una plataforma gestionada: `RENDER`, `PRODUCTION` (booleans `true`/`1`/`yes`/`on`, sense distingir majúscules) o qualsevol de `K_SERVICE`, `K_REVISION` (Cloud Run), `CLOUD_RUN_JOB`, `RENDER_SERVICE_ID` (només cal que estiguin definides); o
  - el host de `FIREBASE_AUTH_EMULATOR_HOST` no és local: només `localhost`, `127.0.0.1`, `::1` o `host.docker.internal` (admet `host:port`, `[::1]:9099` i URLs amb esquema).
  `CI=true` **no** bloqueja l'emulador (els e2e poden córrer-hi) **[FET]**. Tests: `apps/auth/tests/unitaris/test_security_emulator_guard.py`. Tot i la guarda, no definiu mai `FIREBASE_AUTH_EMULATOR_HOST` a Render, Cloud Run ni Actions.
- Els tests continuen sense inicialitzar Firebase (`TESTING`/`pytest`) encara que la variable existeixi.
- Els [tests e2e](../guides/e2e.md) i `python manage.py dev_token <usuari>` usen aquest emulador (`apps/core/e2e/tokens.py`): creen els comptes, amb el claim `role: 'admin'` si toca, i renoven els tokens sols **[FET]**.

## Custom claims
- Admin ⇔ `decoded_token['role'] == 'admin'` **[FET]**. La regla és en un sol lloc, `apps/core/rls_hook.py: is_admin_claims` (igualtat exacta sobre el claim verificat): la fan servir `is_firebase_admin` i `app.is_admin` de la RLS, i tots dos hi afegeixen que el compte no estigui bloquejat **[FET]**.
- `scripts/manage_admins.py`: `add_admin` posa `role='admin'` (L27-36), `remove_admin` elimina `role` (L49-58), `check_admin`, `list_users` (L71-117). Ús per línia d'ordres (`sys.argv`, L127-148).
- `add` i `remove` acaben amb `auth.revoke_refresh_tokens(uid)`: es tanquen les sessions de l'usuari i ha de tornar a iniciar sessió. Amb `remove`, l'API rebutja a l'instant els tokens d'admin que encara no han caducat **[FET]**.
- Els claims nous **només arriben al backend quan el client té un token nou** **[INFERÈNCIA, comportament estàndard de Firebase]**.

## Flux
Vegeu [flows/00-auth-request-pipeline.md](../flows/00-auth-request-pipeline.md).

## Gotchas
- `_env_flag` interpreta `RENDER`/`PRODUCTION` com a booleans (`true`, `1`, `yes`, `on`); només serveix a la guarda de l'emulador (a `settings.py`, per triar `env/.env.*`) **[FET]**.
- A GitHub Actions `process-visits.yml` posa `PRODUCTION='true'` perquè `settings.py` triï `env/.env.production`; la clau, però, ve del secret `FIREBASE_SERVICE_ACCOUNT_KEY` **[FET]**.
- `check_revoked=True` només es fa als tokens amb `role == 'admin'` (`apps/auth/middleware.py`): el token revocat d'un usuari normal continua sent vàlid fins que caduca (≈1 h) **[FET]**. Firebase compara segons sencers: un token emès el mateix segon de la revocació encara val **[FET]**.
- `httpTimeout` és de 5 s (`HTTP_TIMEOUT_SECONDS`, `firebase_config.py`): el SDK en posa 120 per defecte i ocuparia l'únic worker **[FET]**.
- Versions antigues de la documentació parlaven de `admin: true` o de `FIREBASE_ADMIN_UIDS`: **obsolet** ([design/decisions.md ADR-3](../design/decisions.md)).

## Guies relacionades
[firebase-credentials.md](../guides/firebase-credentials.md) (configurar el service account) · [admin-management.md](../guides/admin-management.md) (fer/treure admins) · [client-auth-usage.md](../guides/client-auth-usage.md) (enviar el token des del client).

## Edat i bloqueig (feature images) [FET]
No són custom claims: l'edat confirmada (`age_confirmed_at`) i el bloqueig (`is_blocked`) viuen a `users.users` de PostgreSQL (chunk 3) i els comproven `IsAgeConfirmed` / `IsNotBlocked`; tot endpoint autenticat exigeix a més fila a `users.users` (`HasProfile`, 403 `profile_required`) ([flux 12](../flows/12-media-moderation.md), [flux 1](../flows/01-user-profile.md)). El backend no deshabilita el compte de Firebase Auth en bloquejar un usuari.
