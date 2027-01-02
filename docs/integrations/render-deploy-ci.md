# Integració — Render, GitHub Actions, SonarCloud i Codecov

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

## Render (`render.yaml`)
- Servei web `refugis-lliures-backend`, `env: python` (L1-4).
- Build: `./build.sh` → `pip install -r requirements.txt` + `python manage.py collectstatic --no-input` + `compileall` del codi propi (`build.sh`; sense això cada arrencada el torna a compilar; `checked-hash` perquè segueixi valent encara que la còpia canviï la data dels fitxers). **No** executa migracions **[FET]**.
- Start: `gunicorn --config=gunicorn.conf.py refugis_lliures.wsgi:application` (L6).
- Variables definides al YAML: `RENDER="1"`, `DJANGO_SETTINGS_MODULE` (L7-11). La resta (comentades a L12-22) es configuren al dashboard → **[NO VERIFICAT]**: `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CORS_*`, `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`; a més el codi necessita `FIREBASE_SERVICE_ACCOUNT_KEY` (només Auth) i `R2_*`. `REDIS_URL` ja no cal (D43).
- Límit de peticions: `UPSTASH_REDIS_REST_URL` i `UPSTASH_REDIS_REST_TOKEN` (sense elles, compta en memòria). Fora de Render cal també `RATE_LIMIT_IP_HEADER` ([flux 14](../flows/14-rate-limiting.md)) **[FET]**.
- App Check: `APP_CHECK_MODE` (`off` per defecte, `observe`, `enforce`; [flux 15](../flows/15-app-check.md)) **[FET]**.
- URL pública: `https://refugislliures-backend.onrender.com` (segons `.github/workflows/ping-website.yml:16-17`) **[FET]**.

## Gunicorn (`gunicorn.conf.py`)
`bind 0.0.0.0:$PORT`, **1 worker** `sync`, `timeout 30`, `max_requests 10000` (+jitter 1000; en reciclar-se el worker es pot tallar una petició i els comptadors en memòria tornen a zero), `preload_app=True`, logs a stdout/stderr.

**Arrencada**: el recollector de memòria de Python s'atura mentre es carrega el codi, i `when_ready` carrega les rutes abans de crear el worker, el torna a engegar i deixa fora de les passades el que ja hi ha carregat (`gc.freeze`). El que no cal per atendre una petició es carrega el primer cop que es fa servir: Pillow i HEIC (`image_processing_service`; les constants són a `apps/uploads/media/media_types.py`), els avisos de Firebase (`firebase_admin.messaging`, `instance_id`) i l'esquema de Swagger (`apps/core/swagger/schema.py`). Ho comprova `apps/core/tests/unitaris/test_startup_imports.py`. Firebase Admin s'inicialitza igualment en arrencar **[FET]**.

El registre d'accés només té hora, mètode, camí, estat, mida i mil·lisegons. Al camí, tot el que no és una paraula fixa de les rutes surt com a `*` (`GET /api/users/*/visits/ 200`): ni UID, ni query, ni IP, ni navegador. Una petició HTTP mal formada hi surt sense camí (`POST - 400`) i, a part, gunicorn n'escriu un avís al registre d'errors que sí que porta la IP. Per lligar una petició amb un error serveix l'`error_id` de les respostes 500 **[FET]**.

### Dos workers quan hi hagi 1 GB
Amb `workers = 2` (`sync`, `preload_app` i `gc.freeze`) l'API contesta mentre l'altre procés confirma fotos. **No s'ha activat perquè a 512 MB es queda sense memòria més sovint que amb un worker.** Mesurat a 0,1 CPU amb l'API simulada **[FET]**:

| Cas | Un worker (API d'abans de les millores) | Dos workers |
|---|---|---|
| Lectura mentre es confirmen 10 fotos de l'app, mediana · màxim | 9,5 s · 12,2 s | 0,1 s · 0,3 s |
| Lectura mentre tres persones confirmen 4 fotos, màxim | 33,3 s | 12,9 s |
| Memòria amb fotos de l'app, una i tres persones | 234 MB | 211 i 269 MB |
| Tres WebP de 20 MP, 512 MB | 511 MB, cap caiguda | 531 MB, 2 caigudes (i 2 més a cada una de dues repeticions que tornaven la memòria al sistema després de cada foto) |
| Dos JPEG progressius de 79 MP, 512 MB | 505 MB, cap caiguda | 530 MB, 1 caiguda, tornant la memòria al sistema |
| 20 MP o 79 MP i una llista sencera en bucle, 1 GB | 535 MB | 562 i 580 MB, cap caiguda |

Per activar-ho cal, a més de `workers = 2`:
1. Processar un sol fitxer alhora entre processos: `fcntl.flock` no bloquejant, reintentat fins a `start_before` i, si no arriba el torn, `retry_later`. El sistema l'allibera si el procés mor. Cada torn ha d'obrir el fitxer: amb un descriptor heretat del procés pare, els dos fills compartirien el pany.
2. Respondre `retry_later`, i no un 500, quan `_lock_intents` topa amb el `lock_timeout` de 5 s: el mòbil pot repetir una confirmació que l'altre procés encara té a mitges.
3. Comptar dues connexions a Postgres (i una més per procés mentre s'envien avisos), i que el límit de peticions en memòria, el de quan Upstash no respon, és per procés: deixaria passar fins al doble.

Si dues persones confirmen alhora, la segona ocupa l'altre worker mentre espera torn (10 s com a màxim) i la resta s'espera, com avui.

## Selecció d'entorn (`refugis_lliures/settings.py:20-34`)
Si `RENDER` o `PRODUCTION` valen `true`/`1`/`yes`/`on` (sense distingir majúscules; `PRODUCTION=false` **no** compta, igual que a `firebase_config`) → `env/.env.production`; si no → `env/.env.development`; si el fitxer no existeix → `decouple.config` normal (variables d'entorn). A Render, `env/` no existeix (no versionat) → es llegeixen les variables d'entorn del servei **[INFERÈNCIA]**.

Variables (noms) a `env/.env.development` i `env/.env.production`: `SECRET_KEY, DEBUG, ALLOWED_HOSTS, CORS_ALLOW_ALL_ORIGINS, CORS_ALLOWED_ORIGINS, FIREBASE_SERVICE_ACCOUNT_KEY` (`REDIS_URL` ja no cal: eliminada al chunk 11). `env/api-keys.env` conté les mateixes claus i **cap fitxer del codi el referencia** **[FET]**.

## GitHub Actions (`.github/workflows/`)
| Workflow | Disparador | Què fa |
|---|---|---|
| `django.yml` | push a `main`, `develop`, `migration` i qualsevol PR | Servei `postgis/postgis:18-3.6` → `apt-get install gdal-bin libgdal-dev postgresql-client` → Python 3.14 (`actions/setup-python`) → `pip install tox` → *bootstrap* de la BD de proves (`scripts/dev/setup_local_postgres.sh`, amb `PGHOST=localhost`, `PG_START_CLUSTER=0`; exporta `TEST_DATABASE_URL_*` a `$GITHUB_ENV`) → `tox -e py` (pytest + coverage XML) → Codecov (`CODECOV_TOKEN`) → SonarQube scan (`SONAR_TOKEN`) |
| `docker.yml` | PR i push a `migration` que toquin la imatge | Construeix i arrenca la imatge en arm64, sense publicar-la ([docker.md](docker.md)) |
| `ping-website.yml` | cron `*/9 * * * *` + manual | `curl` a `/swagger/`; falla si no és 200/301/302 |
| `process-visits.yml` | cron `0 3 * * *` (UTC) + manual | GDAL + `pip install -r requirements.txt` → `python manage.py process_yesterday_visits`, `release_unchecked_proposals` i, si la variable `PURGES_ENABLED` és `true`, les tres purgues; secrets `DATABASE_URL_APP`, `FIREBASE_SERVICE_ACCOUNT_KEY` i `PRODUCTION='true'`; només `purge_upload_intents` rep també `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT` i `R2_BUCKET_NAME` |
| `close-renovations.yml` | cron `7 8 * * *` (UTC) + manual | GDAL + `pip install -r requirements.txt` → `python manage.py close_ended_renovations`: tanca les reformes passades de data i n'avisa ([flux 7](../flows/07-renovations.md)); secrets `DATABASE_URL_APP` i `FIREBASE_SERVICE_ACCOUNT_KEY`. GitHub només executa els cron de la branca per defecte **[FET]**; que els secrets hi siguin i apuntin a la BD de l'API **[NO VERIFICAT]** |

Les accions de tercers van fixades al SHA d'un commit, amb la versió al comentari (una etiqueta es pot moure i el codi nou llegiria els secrets), i el `GITHUB_TOKEN` és de només lectura (`ping-website.yml`, sense cap permís) **[FET]**. No hi ha Dependabot: per pujar-ne una, busca el SHA amb `gh api repos/<owner>/<repo>/commits/<etiqueta> --jq .sha`.

### CI i PostgreSQL (migració, chunk 1) [FET]
- El servei de Postgres és efímer (contrasenya de superusuari només per a CI, no secreta) i de la **mateixa versió major que Neon (17)**. La Neon real **no** s'usa mai a CI.
- El *bootstrap* de la BD de proves escriu la sortida de l'script a un fitxer (`$RUNNER_TEMP/pg.env`) abans de fer `eval`, de manera que si falla **el pas falla en veu alta** (dins d'`eval "$(...)"` l'error s'ignoraria i els tests caurien a SQLite sense avisar), i després comprova que `TEST_DATABASE_URL_APP` i `TEST_DATABASE_URL_MIGRATOR` no són buides **[FET]**.
- GDAL/GEOS són necessaris perquè `django.contrib.gis` sempre és actiu (vegeu [neon.md](neon.md)).
- `tox.ini` té `passenv = TEST_DATABASE_URL_APP, TEST_DATABASE_URL_MIGRATOR`: sense això tox no hi passaria les variables i els tests de BD se saltarien/fallarien.
- Les PR passen la CI sigui quina sigui la branca base, també les encadenades (una PR que parteix d'una altra).

## SonarCloud (`sonar-project.properties`)
`projectKey=jordirev_RefugisLliures_Backend`, `organization=jordirev`, `sources=apps`, coverage de `coverage.xml` (tox: `--cov=apps`; `.coveragerc` amb `source = apps`). Exclou migracions, tests, settings, urls, `apps.py` i `__init__`, i del coverage també `core/swagger/`.

## Tasques programades: què està actiu
| Mecanisme | Estat |
|---|---|
| GitHub Actions `process-visits.yml` | **Actiu** (és el mecanisme real) **[FET]**; execució correcta depèn dels secrets **[NO VERIFICAT]** |

## Dependències [FET]
`requirements.txt` és el que s'instal·la a producció (`build.sh`, `process-visits.yml`); les eines de test (`pytest`, `pytest-cov`, `pytest-django`, `coverage`, `tox`) són a `requirements-dev.txt`, que inclou l'anterior i és el que instal·la `tox.ini`.

### Mitjans (feature images)
`requirements.txt` afegeix `Pillow`, `pillow-heif`, `imageio-ffmpeg` (porta el binari estàtic d'ffmpeg, ~70 MB; no cal apt), `ImageHash` (numpy/scipy/PyWavelets) i `blurhash` (pur Python). El build de Render les instal·la amb `build.sh`. El processament d'imatges/vídeos és síncron i usa uns 100 MB de RAM amb una foto de mòbil i **fins a uns 450 MB amb una imatge preparada** (mesurat a Windows; [flux 3](../flows/03-refuge-media-upload.md)), a més de la base del procés: amb una instància de 512 MB no n'hi ha prou, cal 1 GiB o baixar `IMAGE_MAX_DECODE_BYTES`. CI executa també els tests reals amb ffmpeg.

## Gotchas
- `RENDER="1"` vs `RENDER=='true'` a `apps/auth/firebase_config.py:21,27` **[NO VERIFICAT]** si Render el sobreescriu.
- 1 worker sync + timeout 30 s → mentre es processa una confirmació de pujades (fins a uns 25 s) el servei no atén ningú més ([TECH_DEBT I1](../TECH_DEBT.md)) **[FET]**.
- `tox.ini` declara `py314` i CI executa `tox -e py` amb Python 3.14 **[FET]**; `process-visits.yml` també fixa 3.14. `.python-version` (`3.14`) fixa la versió de Python de Render **[INFERÈNCIA: Render llegeix `.python-version`]**. Els tests locals en contenidor i l'entorn `.venv` també són 3.14 ([guides/testing.md](../guides/testing.md)).
- El workflow de visites s'executa a les 3:00 **UTC** (4-5 h a Madrid); com que el procés calcula «ahir» en hora de Madrid, és correcte **[INFERÈNCIA]**.

## Neon (variables d'entorn) [FET]
`DATABASE_URL_APP` (rol `app`, pooler), `DATABASE_URL_MIGRATOR` (rol `migrator`, directa) i `NEON_BRANCH`. Es llegeixen de `env/.env.*` (o de l'entorn) amb `decouple`; `TEST_DATABASE_URL_APP` / `TEST_DATABASE_URL_MIGRATOR` (Postgres de proves) tenen prioritat només dins pytest o amb `USE_TEST_DATABASE=1` (D37). `default` és Postgres si hi ha alguna URL `app`; l'àlies `migrator` només existeix si hi ha la URL del migrator. CI defineix només les `TEST_*` (cap secret). `NEON_USE_POSTGIS_ENGINE` ja no existeix. Detall: [neon.md](neon.md).

**Pendent de desplegament [NO VERIFICAT]**: ni `build.sh` ni `render.yaml` instal·len GDAL/GEOS ni defineixen `DATABASE_URL_APP`; amb `django.contrib.gis` sempre actiu, un desplegament a Render sense GDAL no arrencaria. El PO ha decidit (30/10/2026) desplegar a **Cloud Run o Oracle**, no a Render: GDAL/GEOS entren al Dockerfile del nou entorn i Render deixa de ser el destí. El desplegament queda fora del chunk 1 ([TECH_DEBT.md](../TECH_DEBT.md) P1). Les migracions no s'executen al build: `python manage.py migrate --database=migrator`.

## Accions pendents del PO (neteja, chunk 11, D43)
El codi ja no usa Redis ni Firestore; aquestes accions són a la consola/dashboard i no es poden fer des del codi:
1. **Render**: eliminar la variable `REDIS_URL` i l'add-on/instància de Redis, si n'hi ha. **Fet pel PO el 30/10/2026.**
2. **Firebase Console**: quan es consideri oportú (després de validar la migració), esborrar les dades de Firestore (col·leccions antigues). Només després d'una còpia si es vol conservar l'històric. **Fet pel PO el 30/10/2026.**
3. **Mantenir** les credencials de Firebase Auth (`FIREBASE_SERVICE_ACCOUNT_KEY`): `firebase-admin` encara verifica tokens i gestiona usuaris i claims.

## Guies relacionades
[firebase-credentials.md](../guides/firebase-credentials.md) · [r2-render-setup.md](../guides/r2-render-setup.md) · [daily-visits-process.md](../guides/daily-visits-process.md) · [testing.md](../guides/testing.md)
