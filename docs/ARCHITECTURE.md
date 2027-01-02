# Arquitectura del backend

> Llegenda: **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa. Vegeu [README](README.md).

## 1. Stack

| Peça | Detall | Font |
|---|---|---|
| Framework | Django 5.2.20 LTS + Django REST Framework 3.18.3, Python 3.14 | `requirements.txt`, `.python-version` |
| Base de dades relacional (migració) | **PostgreSQL 17 + PostGIS** (Neon) com a BD `default` de Django amb el rol `app` (`ATOMIC_REQUESTS`, subjecte a RLS) i l'àlies `migrator` (DDL); `psycopg[binary]` 3.2.9, GeoDjango | `refugis_lliures/settings.py` (`DATABASES`), [integrations/neon.md](integrations/neon.md) |
| Autenticació | Firebase Auth (ID tokens JWT) + custom claim `role`; `firebase-admin` s'usa **només** per a Auth (Firestore eliminat al chunk 11, D43) | `apps/auth/middleware.py`, `apps/auth/permissions.py` |
| Media | Cloudflare R2 (API S3) via `boto3` | `apps/uploads/media/r2_config.py`, `apps/uploads/media/r2_media_service.py` |
| Cache | Cap cache de dades, excepte el catàleg públic de refugis en memòria del procés (`apps/refuges/catalog.py`, [GOTCHAS #110](GOTCHAS.md)); `CACHES` = `LocMemCache` per defecte (Redis eliminat al chunk 11, D43) | `refugis_lliures/settings.py` (`CACHES`) |
| Docs API | `drf_yasg` → `/swagger/`, `/redoc/`, `/swagger.json` | `apps/core/swagger/schema.py` (es carrega a la primera visita, des de `views.py`); l'esquema es genera un cop per procés |
| Servidor | gunicorn (1 worker sync, timeout 30 s) + whitenoise | `gunicorn.conf.py:12-19`, `refugis_lliures/settings.py:68` |
| Deploy | Render (`render.yaml`), CI a GitHub Actions | vegeu [integrations/render-deploy-ci.md](integrations/render-deploy-ci.md) |

**Migració Firestore → PostgreSQL acabada (chunk 11, neteja, D43)** ([migration/PLAN.md](migration/PLAN.md), [migration/PROGRESS.md](migration/PROGRESS.md)). Chunk 1 (infraestructura), **chunk 2 (refugis)**, **chunk 3 (usuaris)**, **chunk 4 (visites)**, **chunk 5 (reformes)**, **chunk 6 (dubtes i respostes)**, **chunk 7 (experiències i pujades)** **chunk 8 (propostes de refugi)** i **chunk 9 (moderació i auditoria)** fets: `default` és Postgres/PostGIS amb el rol `app` i `ATOMIC_REQUESTS=True`; `migrator` és l'àlies per a DDL (`python manage.py migrate --database=migrator`); `django.contrib.gis` sempre actiu → **el runtime necessita GDAL/GEOS** (pendent de desplegament, [TECH_DEBT.md](TECH_DEBT.md) P1) **[FET]**. **Els refugis (catàleg, serveis, enllaços i mitjans) ja viuen a PostgreSQL** a l'app `apps/refuges`; **els usuaris (`users`, perfil públic, avatar, preferits, visitats, moderació d'usuari) ja viuen a PostgreSQL** a `apps/accounts` (chunk 3; `api/models/user.py`, `UserDAO`, `UserController`, `UserMapper` i `user_serializer` s'han eliminat). **Les visites (`activity.visit_participants` i la vista `refuge_visit_totals`) ja viuen a PostgreSQL** a `apps/visits` (chunk 4; `RefugeVisitController`, `RefugeVisitDAO`, mapper, model i serializer legacy eliminats; el job diari és `apps/visits/management/commands/process_yesterday_visits`; una visita són les files dels qui hi van, sense taula pròpia: migració `visits.0003`, GOTCHAS #93). **Les reformes (`activity.renovations`, enllaç del grup, participants i expulsats) ja viuen a PostgreSQL** a `apps/renovations` (chunk 5; les vistes i el serializer de `api/` s'han eliminat; el codi legacy de Firestore s'ha eliminat al chunk 8, [TECH_DEBT R15](TECH_DEBT.md)). **Els dubtes i respostes (`activity.doubts`, `activity.answers`) ja viuen a PostgreSQL** a `apps/doubts` (chunk 6; el codi legacy `DoubtController`/`DoubtDAO` s'ha eliminat al chunk 8, [TECH_DEBT D1](TECH_DEBT.md)). **Les experiències (`activity.experiences`, amb la mitjana de condició del refugi mantinguda per un *trigger*) i les pujades de mitjans (`moderation.upload_intents`; el mitjà publicat va a `refuges.refuge_media`, també amb `experience_id`, o a `users.user_avatars`) ja viuen a PostgreSQL** a `apps/experiences` i `apps/uploads` (chunk 7; `ExperienceController`/`ExperienceDAO`/model/mapper, `MediaUploadController`, `UploadIntentDAO` i `IsExperienceCreator` a les vistes han desaparegut; `purge_upload_intents` és el job horari d'intents, [TECH_DEBT R18](TECH_DEBT.md)). **Les propostes de refugi (`proposals.refuge_proposals`) ja viuen a PostgreSQL** a `apps/proposals` (chunk 8: `jsonb` amb `payload` i `refuge_snapshot`, FK `SET NULL`, RLS; aprovar és **una transacció** amb `SELECT … FOR UPDATE` de la proposta que escriu el catàleg `refuges`/`refuge_amenities`/`refuge_links`, que el rol `app` només pot escriure sota RLS com a admin o sistema; `RefugeProposalController`/`DAO`/estratègies, `DoubtController`/`DAO`, `RenovationController`/`DAO`, `ConditionService` i `IsRenovationCreator` s'han eliminat). **La moderació i l'auditoria ja viuen a PostgreSQL** (chunk 9, D40, D41): `apps/moderation` (`moderation.media_reports`, `moderation.moderation_notices`, `moderation.moderation_hash_blocklist`; vistes de denúncia, llistat/resolució d'admin i avisos; `register_upload_block` per a les pujades bloquejades) i `apps/audit` (`audit.audit_logs`, `AuditLogService.log` que mai llança). RLS a les tres taules de moderació i a l'auditoria; la llista de hashes és **il·legible per a `app`** i només es consulta amb `moderation.fn_hash_match` (`SECURITY DEFINER`); la retenció CSAM és `legal_hold` (5 anys) amb triggers `SECURITY DEFINER` en esborrar usuari/refugi (`users.fn_users_detach_legal_hold`, `refuges.fn_refuges_detach_legal_hold`) que desvinculen sense perdre `details`. Comandes: `purge_audit_logs`, `purge_moderation` (al workflow diari, apagades: [TECH_DEBT R18](TECH_DEBT.md)) i `load_hash_blocklist <csv>` ([guides/hash-blocklist.md](guides/hash-blocklist.md)). La cua d'R2 (`media_deletion_queue`) no s'ha implementat (D40, [TECH_DEBT R16](TECH_DEBT.md)). `MediaReportController`, DAOs, mappers i models de moderació/auditoria de `api/` s'han eliminat; la resta de models de `api/models/` són `@dataclass` sense cap ús viu. **Al chunk 11 (D43) s'ha eliminat tot Firestore** (`RefugiLliureDAO`/`Controller`/`Mapper`, models i serializers `Refugi*`, `firestore_service`), la cache de Redis (`cache_service`, `django-redis`, `REDIS_URL`) i les rutes `/api/cache/*`; el health check ara només comprova PostgreSQL i que Firebase Admin estigui inicialitzat ([TECH_DEBT R5](TECH_DEBT.md) resolt) **[FET]**. Estat intermedi (D19–D22, D38): el perfil propi ja compta experiències i reformes per SQL i l'esborrat d'usuari ja no executa cap pas de Firestore (`_firestore_steps` buida; [TECH_DEBT U2](TECH_DEBT.md)) **[FET]**. Postgres també el fan servir el health check i el hook de RLS **[FET]**. Les carpetes `api/controllers/`, `api/daos/` i `api/mappers/` ja no existeixen. `api/admin.py` no registra cap model **[FET]**.

Si no hi ha cap URL de Postgres (`DATABASE_URL_APP` / `TEST_DATABASE_URL_APP`), `default` cau a SQLite (`db.sqlite3`), només perquè els tests sense BD puguin carregar la configuració **[FET]**.

## 2. Estructura de directoris

```
refugis_lliures/        settings.py, urls.py (arrel: admin/, api/ —inclou el urls.py de cada app—, swagger/), wsgi/asgi
apps/                   features migrades a PostgreSQL: una app Django per feature (estil HackSoft; la carpeta `api/` ja no existeix)
  core/                 nucli compartit: rls_hook.py (hook de RLS per petició; `CoreConfig.ready()`), timezone_utils.py, age_utils.py, swagger/ (examples, error_responses, views: esquema OpenAPI), management/commands/check_neon.py, errors.py (`invalid_data`: 400 de validació; `server_error`: 500 amb `error_id`), ids.py (`parse_uuid`), db_errors.py (`constraint_name`, `fk_checked_now`), rls.py (rls_context, system_context, helpers de polítiques RLS), middleware.py (límit d'1 MB del cos), db_functions.py (`UUIDV7`, `TransactionNow`, peces dels `CHECK` de text), migration_utils.py, purge.py (purga per lots), testing.py, migracions core.0001/0002 (schemas, funcions core.*, grants)
  auth/                 (label `firebase_auth`) Firebase Auth: authentication.py (DRF), permissions.py (també `ContentWritePermissionsMixin`: bloqueig i edat a les escriptures de contingut), middleware.py (FirebaseAuthenticationMiddleware), firebase_config.py (`ready()` inicialitza Firebase Admin), tests/
  health/               `GET /api/health/`: views, serializers, services (check_database), middleware (HealthDatabaseErrorMiddleware: 503 si Postgres cau), urls, tests/
  accounts/             usuaris (chunk 3): models (UserAccount, UserPublicProfile, UserAvatar, Language, FavouriteRefuge, VisitedRefuge), selectors, services, serializers, views, urls (`users/`), migracions 0001–0002, tests/
  refuges/              models, selectors (lectures), services (escriptures), serializers, views, urls, management/commands/load_refuges.py, migrations, tests/
  experiences/          experiències (chunk 7): models (Experience), selectors, services, serializers, views, urls (`experiences/`), migració 0001 (FK, RLS, trigger de condició), tests/
  proposals/            propostes de refugi (chunk 8): models (RefugeProposal), selectors (llistes), services (crear amb duplicats, aprovar/rebutjar en transacció, esborrat amb R2), serializers (payload validat), views, urls (`refuges-proposals/`, `my-refuges-proposals/`), migració 0001 (CHECK `jsonb`, FK `SET NULL`, RLS, escriptura del catàleg per a admin/sistema), tests/
  uploads/              pujada directa de mitjans (chunk 7): models (UploadIntent), services (intents, confirmació, `process_and_publish`, purga), serializers, views, urls (`media/upload-intents/`), management/commands/purge_upload_intents.py, migració 0001, tests/
  moderation/           moderació (chunk 9): models (MediaReport, ModerationNotice, HashBlocklistEntry), selectors, services (denunciar, resoldre amb retenció CSAM, `register_upload_block`, purga), serializers, views, urls (`media/reports/`, `admin/media-reports/`, `users/<uid>/moderation-notices/`), management/commands/{unblock_user,purge_moderation,load_hash_blocklist}.py, migracions 0001–0002 (RLS, `fn_hash_match`, triggers `legal_hold`), tests/
  audit/                auditoria (chunk 9): model AuditLog, `AuditLogService.log` (mai llança), management/commands/purge_audit_logs.py, migracions 0001–0002, tests/
  idempotency/          `Idempotency-Key` dels POST que creen files: decorador `@idempotent`, model IdempotencyKey (`users.idempotency_keys`), services, migració 0001, tests/ ([flux 13](flows/13-idempotency.md))
  notifications/        notificacions push: models (PushDevice, NotificationMute), messages (textos en 8 idiomes), services (`notify`, registre de mòbils), views, migració 0001 (RLS), tests/ ([flux 16](flows/16-push-notifications.md))
scripts/                manage_admins.py (custom claims), dev/setup_local_postgres.sh (Postgres local de proves)
docs/                   documentació (aquesta carpeta): flows, integrations, recipes, guides, design, deep-dives
env/                    .env.* i service accounts — NO versionat, NO llegir valors
```

## 3. Capes i contractes

### 3.1 Features migrades a PostgreSQL (patró nou: `apps/<feature>/`, referència: `apps/refuges`)

```
HTTP → IpGateMiddleware (429) → FirebaseAuthenticationMiddleware → RateLimitMiddleware (429, o 403 si està bloquejat) → hook de RLS (set_config) → View (APIView) + permission_classes
     → Serializer (entrada) → selectors (lectures) / services (escriptures) → models (ORM + RLS) [+ R2MediaService]
```

| Capa | Contracte |
|---|---|
| **View** (`views.py`) | `APIView` fina: declara `permission_classes`, valida l'entrada amb el serializer, crida un *selector* o un *service*, tradueix les excepcions de domini a HTTP i serialitza. Sense accés directe a l'ORM. Errors 500: `apps.core.errors.server_error(missatge específic, exc)` → `{error, error_id}` (mateix `error_id` al log amb la traça; mai el text de l'excepció). |
| **Selectors** (`selectors.py`) | Lectures: funcions que retornen models, llistes o `QuerySet`. Una consulta (o un `Prefetch`/`ArraySubquery`) per cas d'ús, cap N+1. Sense cache de dades. |
| **Services** (`services.py`) | Escriptures amb regles de negoci: `transaction.atomic`, `select_for_update`, R2. Llancen excepcions de domini (`MediaForbidden`, `MediaNotFound`…), no tuples. |
| **Models** (`models.py`) | `django.db.models` amb `db_table = 'schema"."taula'`, FK `DO_NOTHING` + `db_constraint=False` (les cascades i la RLS són del DDL a la migració). |
| **Serializers** (`serializers.py`) | Contracte JSON (entrada i sortida); sense `ModelSerializer`. |
| **Migracions** | `RunSQL` amb `reverse_sql` per a FK reals, RLS, grants, triggers i vistes (`apps.core.migration_utils`). |

### 3.2 Infraestructura compartida (abans a `api/`)
Després de la neteja (D43) no queda cap domini amb el patró View → Controller → DAO i la infraestructura compartida vivia a `api/`. D43(4) la va deixar allà («moure-la seria un canvi gran sense benefici»); **per ordre del PO, `api/` s'ha eliminat** i el codi ha passat a les apps: autenticació, permisos, middleware de Firebase i `firebase_config` a `apps/auth/` (label `firebase_auth`); hook de RLS, `timezone_utils`, `age_utils`, Swagger compartit i `check_neon` a `apps/core/`; health check (vista, serializer, servei i middleware 503) a `apps/health/`; R2 i processament d'imatge a `apps/uploads/media/` i `MediaItemSerializer` a `apps/uploads/serializers.py`; moderació automàtica a `apps/moderation/selectors.py: hash_match`. Les rutes de l'API s'inclouen des de `refugis_lliures/urls.py` amb el prefix `api/` (les URL públiques no han canviat). Els tests van amb el seu codi (`apps/<app>/tests/`).

### Mapatge error → HTTP [FET]
Les apps usen excepcions de domini que la vista tradueix a HTTP (i `apps.core.db_errors.constraint_name` per als errors de la BD; les FK diferides es comproven a l'acte amb `fk_checked_now`); mai es tria el codi pel text de l'error. Els errors 500 són `{error, error_id}` via `apps.core.errors.server_error`.

## 4. Rutes (`refugis_lliures/urls.py` + `apps/<feature>/urls.py`, prefix `/api/`)

| Ruta | Vista | Mètodes | Permisos efectius |
|---|---|---|---|
| `health/` | `HealthCheckAPIView` | GET | públic |
| `refuges/` | `apps.refuges.views.RefugeCollectionAPIView` | GET | públic (token opcional: `images_metadata`; `visitors` només admins) |
| `refuges/elevation/?lat=&lng=` | `apps.refuges.views.RefugeElevationAPIView` | GET | IsAuthenticated + HasProfile; el servidor consulta Open-Elevation i, si falla, Open-Meteo (RGPD: el client no exposa la IP a tercers); lat/lng invàlids → 400; tots dos caiguts → 500 amb `error_id` |
| `refuges/<id>/` | `apps.refuges.views.RefugeDetailAPIView` | GET | públic (id UUID; un altre format → 404) |
| `refuges/<id>/renovations/` | `apps.renovations.views.RefugeRenovationsAPIView` | GET | IsAuthenticated + HasProfile; `?active_only=true` o `1` només vigents (D32); refugi inexistent o id no UUID → 404 |
| `refuges/<refuge_id>/visits/` | `apps.visits.views.RefugeVisitsAPIView` | GET | IsAuthenticated + HasProfile |
| `refuges/<refuge_id>/visits/<visit_date>/` | `apps.visits.views.RefugeVisitDetailAPIView` | POST, PATCH, DELETE | IsAuthenticated + HasProfile; POST/PATCH a més IsNotBlocked + IsAgeConfirmed |
| `refuges/<id>/media/` | `apps.refuges.views.RefugeMediaListAPIView` | GET | IsAuthenticated + HasProfile |
| `refuges/<id>/media/<path:key>/` | `apps.refuges.views.RefugeMediaDetailAPIView` | DELETE | IsAuthenticated + HasProfile; propietat al service (autor o admin: 403; mitjà inexistent: 403 / 404 si admin; R2 falla: 500 i la fila es conserva) |
| `media/upload-intents/` | `apps.uploads.views.UploadIntentsAPIView` | POST | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed (+ propietat d'experiència al service: 403 `not_owner`; quota de 40 intents pendents: 429 `too_many_pending_uploads`) |
| `media/upload-intents/confirm/` | `apps.uploads.views.UploadIntentsConfirmAPIView` | POST | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed |
| `media/reports/` | `apps.moderation.views.MediaReportsAPIView` | POST | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed |
| `admin/media-reports/` | `apps.moderation.views.AdminMediaReportsAPIView` | GET | IsAuthenticated + HasProfile + IsNotBlocked + IsFirebaseAdmin (`?status=pending|resolved`) |
| `admin/media-reports/<id>/` | `apps.moderation.views.AdminMediaReportDetailAPIView` | PATCH | IsAuthenticated + HasProfile + IsNotBlocked + IsFirebaseAdmin (404 inexistent, 409 `already_resolved`; CSAM: còpia a `moderation-hold/`, 500 si R2 falla) |
| `experiences/` | `apps.experiences.views.ExperienceListAPIView` | GET, POST (només JSON) | IsAuthenticated + HasProfile; POST: + IsNotBlocked + IsAgeConfirmed |
| `experiences/<experience_id>/` | `apps.experiences.views.ExperienceDetailAPIView` | PATCH, DELETE | IsAuthenticated + HasProfile; PATCH: + IsNotBlocked + IsAgeConfirmed (DELETE no, D38); propietat al service (creador o admin; si no, 403 `not_owner`); id inexistent o no UUID → 404; R2 falla en DELETE → 500 i es conserva |
| `doubts/` | `apps.doubts.views.DoubtListAPIView` | GET, POST | IsAuthenticated + HasProfile; POST: + IsNotBlocked + IsAgeConfirmed |
| `doubts/<doubt_id>/` | `apps.doubts.views.DoubtDetailAPIView` | DELETE | IsAuthenticated + HasProfile; propietat al service (creador o admin; si no, 403 `not_owner`) |
| `doubts/<doubt_id>/answers/` | `apps.doubts.views.AnswerListAPIView` | POST | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed |
| `doubts/<doubt_id>/answers/<answer_id>/` | `apps.doubts.views.AnswerReplyAPIView` | POST, DELETE | POST: + IsNotBlocked + IsAgeConfirmed; DELETE: propietat al service (creador de la resposta o admin: 403 `not_owner`; esborra el subarbre) |
| `users/` | `apps.accounts.views.UsersCollectionAPIView` | GET, POST | GET (`?uids=a,b,c`, màxim 50): IsAuthenticated + HasProfile, només la forma pública; POST: IsAuthenticated (**sense** `HasProfile`: crea el perfil) |
| `users/<uid>/` | `apps.accounts.views.UserDetailAPIView` | GET, PATCH, DELETE | GET: IsAuthenticated + HasProfile (d'un altre: només `{uid, username, avatar_metadata}`); PATCH: + IsSameUser; **DELETE: IsAuthenticated + IsSameUser, sense HasProfile** (idempotent, 204 també sense fila; D42) |
| `users/<uid>/avatar/` | `apps.accounts.views.UserAvatarAPIView` | DELETE | IsAuthenticated + HasProfile + IsSameUser |
| `users/<uid>/age-confirmation/` | `apps.accounts.views.UserAgeConfirmationAPIView` | PATCH | IsAuthenticated + HasProfile + IsSameUser |
| `users/<uid>/data-export/` | `apps.accounts.views.UserDataExportAPIView` | GET | IsAuthenticated + HasProfile + IsSameUser (també un bloquejat; un admin rep 403) |
| `users/<uid>/moderation-notices/` | `apps.moderation.views.UserModerationNoticesAPIView` | GET | IsAuthenticated + HasProfile + IsSameUser (l'admin rep 403, D41) |
| `users/<uid>/push-devices/` | `apps.notifications.views` | PUT | IsAuthenticated + HasProfile + IsSameUser |
| `users/<uid>/notification-settings/` | `apps.notifications.views` | GET, PATCH | IsAuthenticated + HasProfile + IsSameUser |
| `users/<uid>/favorite-refuges/` (+ `<refuge_id>/`) | `apps.accounts.views.UserFavouriteRefuges*APIView` | GET, POST / DELETE | IsAuthenticated + HasProfile + IsSameUser |
| `users/<uid>/visited-refuges/` (+ `<refuge_id>/`) | `apps.accounts.views.UserVisitedRefuges*APIView` | GET, POST / DELETE | IsAuthenticated + HasProfile + IsSameUser |
| `users/<uid>/visits/` | `apps.visits.views.UserVisitsAPIView` | GET | IsAuthenticated + HasProfile + IsSameUser |
| `renovations/` | `apps.renovations.views.RenovationListAPIView` | GET (vigents), POST | IsAuthenticated + HasProfile; POST: + IsNotBlocked + IsAgeConfirmed (D35) |
| `renovations/finished/` | `apps.renovations.views.FinishedRenovationsAPIView` | GET (acabades, només les de l'usuari) | IsAuthenticated + HasProfile |
| `renovations/<id>/` | `apps.renovations.views.RenovationAPIView` | GET, PATCH, DELETE | IsAuthenticated + HasProfile; PATCH: + IsNotBlocked + IsAgeConfirmed; PATCH/DELETE només el creador (service + RLS; un admin tampoc: 403) |
| `renovations/<id>/finish/` | `apps.renovations.views.RenovationFinishAPIView` | POST (donar-la per acabada i avisar) | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed; només el creador (service + RLS); abans de començar → 409 |
| `renovations/<id>/participants/` | `apps.renovations.views.RenovationParticipantsAPIView` | POST | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed (unir-se; creador: 400; expulsat: 403; ja participant: 409) |
| `renovations/<id>/participants/<uid>/` | `apps.renovations.views.RenovationParticipantDetailAPIView` | DELETE | IsAuthenticated + HasProfile; service: el propi participant (surt) o el creador (expulsa) |
| `refuges-proposals/` | `apps.proposals.views.ProposalCollectionAPIView` | POST / GET | IsAuthenticated + HasProfile; POST: + IsNotBlocked + IsAgeConfirmed (409 `possible_duplicates`); GET: + IsNotBlocked + IsFirebaseAdmin |
| `my-refuges-proposals/` | `apps.proposals.views.MyProposalCollectionAPIView` | GET | IsAuthenticated + HasProfile (un admin hi veu només les seves) |
| `refuges-proposals/<id>/confirm/` | `apps.proposals.views.ProposalConfirmAPIView` | POST | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed (només l'autor d'una `to_check`) |
| `refuges-proposals/<id>/` | `apps.proposals.views.ProposalDetailAPIView` | DELETE | IsAuthenticated + HasProfile; només el creador (404 si no) i rebutjada (409 si està aprovada, 409 `proposal_pending` si no està revisada) |
| `refuges-proposals/<id>/cancel/` | `apps.proposals.views.ProposalCancelAPIView` | POST | IsAuthenticated + HasProfile; només el creador (404 si no) i sense revisar (409) |
| `refuges-proposals/<id>/approve/` · `reject/` | `apps.proposals.views.Proposal{Approve,Reject}APIView` | POST | IsAuthenticated + HasProfile + IsNotBlocked + IsFirebaseAdmin (un admin pot aprovar la seva; aprovar pot donar 409 per proposta ja revisada o enllaç d'un altre refugi) |

Fora de `/api/`: `admin/` (Django admin), `swagger/`, `swagger.json|yaml`, `redoc/` (`refugis_lliures/urls.py`). Són públiques i l'esquema costa 100-200 ms de CPU: `apps/core/swagger/views.py` el genera un cop per procés i format, sense `host` ni `schemes` (valen els de la URL del document) **[FET]**. El `cache_timeout` de drf-yasg no serviria: la clau inclou la query i les capçaleres.

**`HasProfile`** [FET]: tot endpoint autenticat llevat de `POST /users/` exigeix fila a `users.users` (403 `profile_required`); el rep abans d'`IsNotBlocked`/`IsAgeConfirmed`. Els admins també necessiten perfil (`scripts/manage_admins.py add` el crea).

**`Idempotency-Key`** [FET]: capçalera opcional dels `POST` de propostes, dubtes, respostes, experiències, reformes i denúncies. Reenviar la mateixa petició torna la primera resposta sense crear res ([flux 13](flows/13-idempotency.md)).

**Límit de peticions** [FET]: totes les rutes poden respondre 429 `rate_limited` i 403 `temporarily_blocked` ([flux 14](flows/14-rate-limiting.md)).

**App Check** [FET]: crear comptes o contingut, les visites i la moderació poden respondre 403 `app_check_failed` ([flux 15](flows/15-app-check.md)).

Notes de nomenclatura **[FET]**: URLs en anglès (`refuges`, `favorite-refuges` amb ortografia americana) però noms de vista `Favourite` (britànica). Les proposals usen `refuges-proposals` (amb "s" a refuges).

## 5. Autenticació i autorització (resum)

Detall complet a [flows/00-auth-request-pipeline.md](flows/00-auth-request-pipeline.md) i [integrations/firebase-auth.md](integrations/firebase-auth.md).

1. `FirebaseAuthenticationMiddleware` (`refugis_lliures/settings.py:74`) verifica `Authorization: Bearer <idToken>` amb `auth.verify_id_token` (els tokens d'admin, també amb `check_revoked=True`) i posa `request.user_uid`, `request.user_claims`, `request.firebase_user`, `request.user`. Rutes amb prefix `EXCLUDED_PATHS` (`/api/health/`, `/api/refuges/`, `/swagger/`, `/swagger.json`, `/swagger.yaml`, `/redoc/`) poden anar sense token (`apps/auth/middleware.py`).
2. `FirebaseAuthentication` (DRF, `apps/auth/authentication.py`) passa a DRF l'usuari verificat pel middleware; no verifica cap token.
3. Permís per defecte: `IsAuthenticated` (`REST_FRAMEWORK` a `refugis_lliures/settings.py`): una vista que oblidi els permisos queda tancada. Tot i així **cada vista ha de declarar els seus** (test de guarda: `apps/auth/tests/unitaris/test_politica_permisos.py`).
4. Admin = custom claim `role == 'admin'` (`apps/core/rls_hook.py: is_admin_claims`). Es gestiona amb `scripts/manage_admins.py`.
5. Gestió d'admins: [guides/admin-management.md](guides/admin-management.md). Per què hi ha middleware **i** classe DRF: [design/decisions.md](design/decisions.md).
6. **[FET]** Permisos basats en `users.users` (PostgreSQL, chunk 3): `HasProfile` (403 `profile_required`), `IsNotBlocked` (403 `user_blocked`) i `IsAgeConfirmed` (403 `age_not_confirmed`), tots a `has_permission`. Llegeixen la fila amb `selectors.get_user` **una sola vegada per petició** (cau a `request._account_cache`, sense Redis; la RLS limita la lectura a la pròpia fila). Un bloqueig té efecte immediat (cap cache de 10 min). Els errors amb codi tenen la forma `{error, code, message}` (`coded_error`, `apps/auth/permissions.py`). Detall: [flows/12-media-moderation.md](flows/12-media-moderation.md).
7. **[FET] Context de RLS per petició**: `apps/core/rls_hook.py` (instal·lat a `CoreConfig.ready`) embolcalla `APIView.perform_authentication` i, després d'autenticar i abans de `check_permissions`, fixa amb **un sol** `set_config(..., true)` (local a la transacció d'`ATOMIC_REQUESTS`) `app.uid` (de l'usuari verificat), `app.is_admin` (només si el claim verificat és `role == 'admin'` i el compte no està bloquejat) i `app.is_system=false`, a totes les vistes DRF. Detall: [flows/00-auth-request-pipeline.md](flows/00-auth-request-pipeline.md).
   - **Excepció a `ATOMIC_REQUESTS` (D42)**: `UserDetailAPIView` és `non_atomic_requests` perquè el `DELETE` ha de comprometre les dades *abans* de cridar Firebase Auth (`delete_user` obre la seva transacció i el seu `rls_context`). Per no perdre el context de RLS ni l'atomicitat de GET/PATCH, la vista sobreescriu `dispatch` i els embolcalla en `transaction.atomic()`; `skip_rls_hook` fa que el hook de RLS se salti el `DELETE`. Vegeu [deep-dive](deep-dives/user-deletion.md) i [GOTCHAS #87, #89](GOTCHAS.md).
8. **[FET] Firebase Auth Emulator**: amb `FIREBASE_AUTH_EMULATOR_HOST` Firebase Admin s'inicialitza sense credencials (`projectId` de `GCLOUD_PROJECT`/`GOOGLE_CLOUD_PROJECT` o `demo-refugis-lliures`); prohibit amb `RENDER`/`PRODUCTION` = `true` (Django no arrenca). Només per a e2e locals: [integrations/firebase-auth.md](integrations/firebase-auth.md).
9. **[FET]** Cap vista crida `check_object_permissions()`, i totes hereten d'`APIView` (no `GenericAPIView`) → **un `has_object_permission` mai s'executaria** (`IsRenovationCreator` s'ha eliminat al chunk 8; reformes comprova la propietat al service) (`IsDoubtCreator` i `IsAnswerCreator` s'han eliminat al chunk 6 i `IsExperienceCreator` al chunk 7: dubtes, respostes i experiències comproven la propietat al service). Només funcionen els permisos basats en `has_permission`: `HasProfile`, `IsNotBlocked`, `IsAgeConfirmed`, `IsSameUser`, `IsFirebaseAdmin`.

## 6. Cache i health check (resum)

**No hi ha cap cache de dades ni Redis** (D43), excepte el catàleg públic de refugis en memòria del procés ([GOTCHAS #110](GOTCHAS.md)): `CACHES` és un `LocMemCache` per defecte perquè Django en necessita un, i l'aplicació no hi desa res. Les rutes `/api/cache/*` han desaparegut. `GET /api/health/` (`AllowAny`) respon `{status, message, firebase, database}`: `database` = consulta trivial a PostgreSQL amb el rol `app`; `firebase` = Firebase Admin inicialitzat (comprovació local, sense xarxa); 200 si tot va bé, 503 si no; mai exposa el text d'una excepció. Detall: [flows/11](flows/11-admin-cache-health.md).

## 7. Patrons de disseny presents [FET]

Detall amb diagrames i motivació: [design/patterns.md](design/patterns.md).


| Patró | On |
|---|---|
| Cerca de refugis | una sola consulta SQL (`apps/refuges/selectors.py: search_queryset`), sense estratègies |
| Aprovació de propostes | `apps/proposals/services.py: approve_proposal`: una transacció amb bloqueig `FOR UPDATE` i `_apply_create/_apply_update/_apply_delete` (les estratègies de Firestore han desaparegut al chunk 8) |
| Llistes d'usuari (preferits/visitats) | `_UserRefugeList` abstracta amb PK composta + `_remove` compartida (`apps/accounts/models.py`, `services.py`); `add_favourite` no fa res si ja hi era i `add_visited` conserva la data més recent; el Template method d'`UserController` ha desaparegut |
| Reenviaments sense duplicats | `@idempotent` (`apps/idempotency/decorators.py`): la resposta 2xx es desa per usuari i clau a la transacció de la creació |

## 8. Convencions

- **Comentaris: per defecte, cap** (criteri de [`no-comments`](https://github.com/cursor/plugins/blob/main/pstack/skills/no-comments/SKILL.md), de Lauren Tan). El nom, el tipus o un test expliquen el codi. Només es queden els que diuen el que el codi no pot dir: un comportament imposat per una dependència, plataforma o protocol, el contracte d'una API, una llicència o un enllaç que explica una restricció. Una restricció pròpia va a un tipus, a un test o a `docs/GOTCHAS.md`. Val també per a les docstrings. Els que queden, en català.
- **Idioma**: missatges d'error majoritàriament en **català**; alguns dominis (refugis, dubtes, propostes, ja a PostgreSQL) retornen errors en **anglès** ("Refugi not found", "Proposal not found"). Identificadors en anglès.
- **Dates**: `settings.TIME_ZONE = 'Europe/Madrid'` i `USE_TZ = True` (decisió del PO, 26/10) **[FET]**. Els instants es desen com a `timestamptz` (UTC) amb el **rellotge de la BD** (`db_default=Now()`, `Now()` als `UPDATE`; l'aplicació no envia `timezone.now()` per a aquestes columnes) i l'API els emet en ISO amb el desplaçament de Madrid (`isoformat_madrid`). Les dates de negoci (`visit_date`, `ini_date`, `fin_date`, `modified_at` del refugi) les calcula l'aplicació amb `get_madrid_today()` (= `timezone.localdate()`); `__date`/`Trunc*` de l'ORM ja converteixen a Madrid. La sessió de Postgres de Django continua en UTC (Django la hi força), de manera que el SQL no pot calcular «avui» (`CURRENT_DATE`): ho vigila `apps/core/tests/integracio/test_timezone.py`. Neon és en `GMT` i el Docker local/CI en `Etc/UTC`, cosa que no afecta res perquè cap consulta en depèn.
- **IDs**: UUID v7 generat per la BD (`DEFAULT uuidv7()`) exposat com a string opac; l'usuari usa l'UID de Firebase.
- **Logging**: nivells estàndard de `logging` (els nivells CACHE/FIRESTORE/DAO han desaparegut al chunk 11). El logger `api` mostra `WARNING`+ (`refugis_lliures/settings.py`).
- **Serializers**: noms `XSerializer` (sortida), `XCreateSerializer`/`XUpdateSerializer` (entrada). Excepcions: `CreateDoubtSerializer`, `CreateAnswerSerializer`, `CreateRefugeVisitSerializer`, `UpdateRefugeVisitSerializer` (prefix en lloc de sufix) (`apps/doubts/serializers.py`, `apps/visits/serializers.py`).
- **Swagger**: exemples a `apps/core/swagger/examples.py`, respostes d'error com a `openapi.Response` a `apps/core/swagger/error_responses.py`.

## 9. Excepcions al patró [FET]

| Excepció | On |
|---|---|
| Permisos que criden DAO/Controller | `HasProfile`/`IsNotBlocked`/`IsAgeConfirmed` criden un selector d'`apps.accounts` (`get_user_for_permissions`) |
| Body d'error amb un objecte Swagger (`{'error': ERROR_500_INTERNAL_ERROR}`) | ocurrències als models antics (`api/views/`). `ERROR_500_INTERNAL_ERROR` és un `openapi.Response` (`apps/core/swagger/error_responses.py:316`). Com es serialitza a JSON: **[NO VERIFICAT]** |
| Imports erronis de `logger` | resolt als models (B7); `api/models/experience.py` ja no existeix |

## 10. Tests

Guia pràctica (comandes, coverage, per què Firebase no s'inicialitza): [guides/testing.md](guides/testing.md).


- Config: `pytest.ini` (`DJANGO_SETTINGS_MODULE=refugis_lliures.settings`, `testpaths=apps`, `--strict-markers`, markers a `pytest.ini`).
- **Tests contra PostgreSQL (chunk 1)** [FET]: `TEST_DATABASE_URL_APP` / `TEST_DATABASE_URL_MIGRATOR` (Postgres local bootstrapat amb `scripts/dev/setup_local_postgres.sh`, o el servei `postgis/postgis:18-3.6` de CI) tenen prioritat sobre `DATABASE_URL_*` dins pytest (o amb `USE_TEST_DATABASE=1`; fora, s'ignoren: D37); `django_db_setup` (`conftest.py` de l'arrel) migra amb `migrator` sobre la BD de proves sense crear `test_*`, i els tests corren com a `app` (RLS activa). La fixture `autouse` `_rls_hook_sense_bd` desactiva el hook als tests sense BD (sense markers `rls`/`django_db`/`db_infra`). Calen GDAL/GEOS; a Windows, contenidor Linux ([guides/testing.md](guides/testing.md)).
- `conftest.py` (arrel: també `django_db_setup`, `app_db`/`migrator_db`, bloqueig de Firebase Admin real (`_block_real_firebase`: `firebase_admin.get_app` falla), mocks d'audit/permisos (`get_user_for_permissions` retorna un `UserAccount` confirmat i no bloquejat) i `_restore_view_policies`, que restaura `permission_classes`/`authentication_classes` de totes les vistes després de cada test; compartits amb `apps/*/tests`) fixa `TESTING=true` i variables R2 falses **abans** d'importar res; amb `TESTING`/`pytest` carregat, Firebase **no s'inicialitza** (`apps/auth/firebase_config.py:15-17,92-94`).
- E2E [FET]: `apps/<feature>/tests/e2e/`, HTTP contra un servidor real amb `python manage.py e2e` ([guides/e2e.md](guides/e2e.md)); la infraestructura és a `apps/core/e2e/`.
- Mocks habituals: `firebase_accounts` (conftest arrel) per a `get_user`/`delete_user` de Firebase Auth; `patch.object` sobre `permission_classes` de les vistes; les apps van contra Postgres amb el rol `app`.
- Estructura: tests de cada feature a `apps/<feature>/tests/` (esquema, constraints, RLS, serializers, selectors i services, vistes de contracte, recomptes de consultes, errors 500 i permisos d'escriptura); infra compartida a `apps/{core,auth,health}/tests/` i `apps/auth/tests/unitaris/test_auth_middleware_permissions.py`; `apps/health/tests/integracio/test_health_check.py` cobreix el health check.
- Execució: `pytest`, `pytest apps/renovations`, `pytest -m views`, `tox` (`tox.ini`: `envlist=py314`, genera `coverage.xml`), (`run_tests.py` s'ha eliminat).
- Coverage (`.coveragerc`) exclou migracions, tests, `settings.py`, `urls.py`, `apps.py`, `__init__.py` i `core/swagger/`; la resta d'`apps/` compta.

## 11. Gotchas / què NO fer
Llista completa: [GOTCHAS.md](GOTCHAS.md). Les més importants:
1. No confiïs en `has_object_permission`: comprova la propietat al service.
2. No canviïs textos d'error sense revisar la vista que en depèn per triar l'HTTP status.
3. Mantén la validació del serializer, del model i del `CHECK` de la BD alineades.

## 12. Deute tècnic detectat
Llista completa per severitat: [TECH_DEBT.md](TECH_DEBT.md). Resum: permisos d'objecte inoperants (crític; parcialment resolt), escriptures multi-document no atòmiques (`ATOMIC_REQUESTS` només cobreix Postgres; l'esborrat d'usuari ja és un procediment únic, D42), runtime sense GDAL/GEOS encara no desplegable (P1), claus R2 amb nom de fitxer del client, `delete_file` que amaga errors, configuració insegura per defecte (`DEBUG=True`, `ALLOWED_HOSTS='*'`, CORS obert).
