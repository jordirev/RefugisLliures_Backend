# Flux 3 — Pujar, llistar i esborrar fotos/vídeos d'un refugi

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Des de la feature *images* l'única pujada és **directa a R2 amb URL PUT prefirmada** + **confirmació** al backend, que fa el processament autoritatiu (neteja de metadades, compressió, tipus real, moderació). **Des del chunk 7 viu a `apps/uploads` i els intents són a PostgreSQL** (`moderation.upload_intents`); el mitjà publicat va a `refuges.refuge_media` (refugi i experiència) o a `users.user_avatars` (avatar). És l'**única** via de pujada: els camins multipart antics s'han retirat (vegeu «Retirat»). Denúncies i moderació: [flux 12](12-media-moderation.md). Avatar: [flux 2](02-user-avatar.md). Experiències: [flux 8](08-experiences.md).

## Contracte d'API (compartit amb el frontend) [FET]

```
POST /api/media/upload-intents/                         IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed
  {target: "refuge"|"experience"|"avatar"|"renovation", refuge_id?, experience_id?, renovation_id?,
   rights_confirmed: true, files: [{content_type, size, taken_at?}],  (màx. 10 fitxers)
   external_source_url?}                                                      (només admin i target=refuge)
  → 201 {uploads: [{upload_id, put_url, headers: {"Content-Type": ...}, expires_in: 600}]}
  Límits: imatge ≤ 15 MB (jpeg/png/webp/heic/heif), vídeo ≤ 50 MB (mp4/quicktime/webm), avatar només imatge (1 fitxer).
  Errors: 400 validació · 403 age_not_confirmed / user_blocked / not_owner (experiència) / not_participant (reforma) · 404 `Refugi not found` / `Experience not found` / `Renovation not found` · 409 renovation_not_finished

POST /api/media/upload-intents/confirm/   {upload_ids: [...]}            (màx. 10)
  → 200 {uploaded: [MediaItem], failed: [{upload_id, reason}]}
  reason ∈ missing_object | too_large | invalid_type | processing_error | moderation_blocked | retry_later
  retry_later: no hi ha hagut temps de processar-lo; segueix pendent → tornar a confirmar els mateixos upload_id (sense repetir el PUT)

MediaItem = {key, url, thumb_url, media_type: "image"|"video", width, height, blurhash,
             creator_uid, uploaded_at, taken_at|null, experience_id|null, renovation_id|null, external_source_url|null}
```

- **`external_source_url`** (fotos importades d'una altra web): la pàgina d'on ve la foto; l'app n'ensenya una etiqueta que l'obre. Només la pot indicar un **admin** (si no, 403 `admin_required`), només amb `target=refuge` i només amb `https` i una web de `SOURCE_HOSTS` (`apps/uploads/serializers.py`; ara, `www.pyrenees-refuges.com`); si no, 400. Es desa a l'intent i es copia al mitjà en confirmar. La data de la foto surt de l'EXIF o de `files[].taken_at`, com a qualsevol altra.
- **`files[].taken_at`** (opcional): quan es va fer la foto. L'app recodifica la foto a WebP abans de pujar-la i l'EXIF s'hi perd; per això envia la data a part. ISO 8601 amb desplaçament o, sense, en hora de Madrid. Es desa a l'intent i es copia a `refuge_media.taken_at` en confirmar **només si el fitxer no porta la data** (si en porta, mana l'EXIF). Una data impossible, futura o anterior al 1900 s'ignora (`null`) i la foto es puja igualment. A un avatar no es desa. No s'accepta cap altra metadada (ni ubicació ni dispositiu).

- Els errors amb codi tenen la forma `{"error": "<codi>", "code": "<codi>", "message": "<text>"}` (`coded_error`, `apps/auth/permissions.py`). Els 400 de validació: `{"error": "Dades invàlides", "details": {...}}`.
- `image/jpg` s'accepta i es normalitza a `image/jpeg` (el header retornat a `headers` és el que s'ha signat i el client l'ha d'enviar tal qual).
- `target=experience` exigeix que l'usuari sigui el creador de l'experiència (o admin); el `refuge_id` es pren de l'experiència (si el cos en porta un i no és el de l'experiència → 400 «refuge_id no correspon a l'experiència»). Ordre: permisos → validació (400) → existència (404) → propietat (403).
- `target=renovation` (fotos de com ha quedat): només qui l'ha creada, els apuntats o un admin (403 `not_participant`), i només quan s'ha acabat (409 `renovation_not_finished`, [flux 7](07-renovations.md)). El `refuge_id` es pren de la reforma, amb la mateixa regla de coherència. Si la reforma s'esborra abans de confirmar, l'intent cau amb ella.
- `confirm` és **idempotent**: tornar a confirmar un `upload_id` ja confirmat retorna el mateix MediaItem; un intent pendent sense objecte a R2 retorna `missing_object` i **es pot reintentar** (fins que caduqui).
- Un `upload_id` inexistent, aliè, caducat o que no és UUID és `failed: missing_object` amb 200 (D38). Si un fitxer del lot coincideix amb la llista de hashes (`moderation_blocked`), l'usuari queda bloquejat i els ids següents surten a `failed` amb `processing_error` sense processar-se (l'intent es queda `pending`; els publicats abans es mantenen). Els ids repetits es processen una sola vegada, deduplicats pel **UUID canònic** (majúscules, sense guions, `{…}` o `urn:uuid:` són el mateix intent).
- GET de refugi (`images_metadata`), `GET /api/refuges/{id}/media/` (`media`), experiències (`images_metadata`) i avatar (`avatar_metadata`) retornen MediaItems. Els items amb `status ≠ visible` només els veuen el seu autor i els admins.

## Endpoints
| Mètode | URL | Vista | Permisos | Body |
|---|---|---|---|---|
| POST | `/api/media/upload-intents/` | `apps.uploads.views.UploadIntentsAPIView` (`media_upload_intents`) | IsAuthenticated + HasProfile + IsNotBlocked + IsAgeConfirmed | JSON (contracte) |
| POST | `/api/media/upload-intents/confirm/` | `apps.uploads.views.UploadIntentsConfirmAPIView` (`media_upload_intents_confirm`) | idem | JSON `{upload_ids}` |
| GET | `/api/refuges/{id}/media/` | `RefugeMediaListAPIView.get` (`apps/refuges/views.py`; PostgreSQL) | IsAuthenticated | — |
| DELETE | `/api/refuges/{id}/media/{key}/` | `RefugeMediaDetailAPIView.delete` (`apps/refuges/views.py`; PostgreSQL) | IsAuthenticated; autor o admin (al service) | — (`key` és `path:`) |

Les rutes d'`upload-intents` són a `apps/uploads/urls.py` (incloses des de `refugis_lliures/urls.py`); comparteixen el prefix `media/` amb les denúncies (`apps/moderation`) **[FET]**.

## Model de dades [FET]
- **`moderation.upload_intents`** (`apps/uploads/models.py: UploadIntent`): `id` (uuid v7 de la BD = `upload_id` de l'API), `user_uid` → `users.users`, `target` (`refuge|experience|avatar|renovation`), `content_type`, `size` (> 0), `quarantine_key` (única, `quarantine/{id}`), `refuge_id` → `refuges.refuges`, `experience_id` → `activity.experiences`, `renovation_id` → `activity.renovations`, `status` (`pending|confirmed|failed`), `rights_confirmed_at`, `created_at`, `expire_at` (= `created_at` + 1 dia), `result_key`, `failure_reason`, `external_source_url`, `taken_at`. `CHECK`s: enumeracions, `upload_intents_shape_ck` (avatar sense refugi ni experiència · refuge: refugi · experience: refugi i experiència · renovation: refugi i reforma), `upload_intents_state_ck` (`confirmed` ⇔ `result_key`; `failed` ⇔ `failure_reason`), `expire_at > created_at`. Les quatre FK són `ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED` (migració `RunSQL`).
- **RLS**: privada. `intents_select`/`intents_update`: el propietari o el sistema; `intents_insert`: a nom propi, `pending` i, si porta `experience_id`, a una experiència pròpia, o `renovation_id`, a una reforma seva o on s'ha apuntat (l'admin, a qualsevol); `intents_delete`: només el sistema (job de purga).
- **Publicació** (`apps/uploads/services.py`): refugi i experiència → `INSERT` a **`refuges.refuge_media`** (`RefugeMedia`, amb `experience_id` si cal; PK = clau R2, `thumb_key`, `creator_uid`, `status`, mides, `blurhash`, `taken_at`, `rights_confirmed_at`); avatar → `users.user_avatars` via `accounts.services.update_avatar_metadata` ([flux 2](02-user-avatar.md)). RLS de `refuge_media`: tothom veu els `visible`; l'autor els seus; l'admin tot. **Ja no hi ha `media_metadata` a Firestore** ni `experiences.media_keys`: els mitjans nous surten a `GET /refuges/{id}/media/`, a `images_metadata` i al perfil (`uploaded_photos_keys`) (es tanquen el que eren GOTCHAS #42 i TECH_DEBT R3).
- R2: `refugis-lliures/{refuge_id}/{uuid}.webp` (imatge, 2048 px de costat llarg) + `{uuid}_thumb.webp` (400 px); vídeo `{uuid}.mp4|.mov|.webm` + `{uuid}_thumb.webp` (pòster). Les claus són **UUID** (no previsibles; el nom original no s'usa mai). Temporals: `quarantine/{upload_id}`. Evidència retinguda: `moderation-hold/...`. `status ∈ visible | hidden_pending_review | removed`; `taken_at` (DateTimeOriginal de l'EXIF o, si no n'hi ha, la data que envia l'app) es desa només a la fila, al fitxer publicat no hi ha cap metadada.
- **Bloqueig per moderació (PostgreSQL, chunk 9)** **[FET]**: la comprovació de hashes és `moderation.fn_hash_match` (taula il·legible per a `app`; es carrega amb `load_hash_blocklist`, [guia](../guides/hash-blocklist.md)). Una coincidència bloqueja l'usuari (si això falla, res no s'esborra i un reintent la torna a detectar) i desa l'evidència a `moderation-hold/<upload_id>` (sense l'UID, D41): els **bytes que han coincidit**, no una còpia de `quarantine/`, que el client encara podria substituir amb la URL PUT. Després, en una transacció (`apps.moderation.services.register_upload_block`), denúncia automàtica `legal_hold`, avís `account_blocked` i auditoria `legal_hold` a `audit.audit_logs`. Si desar-ho falla, es registra i no trenca la confirmació; si el que falla és l'evidència, `quarantine/` no s'esborra (hi queda fins al lifecycle d'1 dia). Ja no queda res d'aquest flux a Firestore.

## Diagrama — pujada directa

```mermaid
sequenceDiagram
    autonumber
    participant C as App
    participant V as UploadIntents*APIView
    participant P as IsNotBlocked/IsAgeConfirmed
    participant SV as apps.uploads.services
    participant DB as PostgreSQL (rol app + RLS)
    participant R2 as R2 (bucket privat)
    participant IP as ImageProcessingService
    participant MS as moderation.fn_hash_match (PostgreSQL)

    C->>V: POST upload-intents {target, refuge_id, rights_confirmed, files}
    V->>P: users.users (PostgreSQL): fila? is_blocked? age_confirmed_at?
    P-->>C: 403 profile_required / user_blocked / age_not_confirmed
    V->>SV: create_upload_intents
    SV->>DB: refugi / experiència existeix (404) · propietari (403) · refuge_id coherent (400)
    SV->>DB: SELECT uuidv7() × n (upload_id abans de signar)
    SV->>R2: presign PUT quarantine/{id} (Content-Type + Content-Length, 600 s)
    SV->>DB: bulk_create upload_intents (un sol INSERT, expire_at +1 dia)
    V-->>C: 201 {uploads:[{upload_id, put_url, headers, expires_in}]}
    C->>R2: PUT bytes (R2 rebutja un altre tipus o mida)
    C->>V: POST confirm {upload_ids}
    SV->>DB: SELECT … FOR UPDATE de tots els intents propis, en ordre de PK
    loop per cada upload_id (únic)
        SV->>SV: sense intent propi → missing_object · passats 10 s de petició → retry_later (segueix pending)
        SV->>R2: HEAD quarantine/{id} → missing_object / too_large
        SV->>R2: GET bytes (≤ límit + 1)
        SV->>IP: process: magic bytes + Pillow/pillow-heif o ffmpeg
        alt no és imatge/vídeo vàlid
            SV->>DB: UPDATE failed invalid_type
        end
        SV->>MS: check(sha256, pHash)
        alt coincidència
            SV->>DB: bloquejar usuari
            SV->>R2: PUT moderation-hold/<upload_id> (els bytes que han coincidit)
            SV->>DB: denúncia CSAM, avís i auditoria → moderation_blocked; la resta del lot no es processa
        end
        SV->>R2: PUT {uuid}.webp + {uuid}_thumb.webp
        SV->>DB: savepoint · INSERT refuge_media (o avatar) · SET CONSTRAINTS ALL IMMEDIATE
        alt falla l'INSERT (FK, RLS, BD)
            SV->>R2: rollback dels fitxers (orfes → log) → failed processing_error
        end
        SV->>DB: UPDATE status=confirmed, result_key
    end
    SV->>DB: COMMIT
    SV->>R2: on_commit: DELETE quarantine/{id} (i avatar substituït); si falla, només log
    V-->>C: 200 {uploaded:[MediaItem], failed:[{upload_id, reason}]}
```

## Processament (`apps/uploads/media/image_processing_service.py`) [FET]
1. **Tipus real** per magic bytes (`detect_media_type`): JPEG `FFD8FF` (també els que porten una segona imatge incrustada, que Pillow anomena MPO: només es fa servir la primera), PNG, `RIFF…WEBP`, caixa `ftyp` (brands heic/heif/mif1 → imatge; isom/mp4x/avc1 → mp4; `qt  ` → quicktime), EBML amb `webm`. Qualsevol altra cosa (PDF, ZIP, EXE, GIF, AVIF, MKV…) → `invalid_type`. El tipus declarat ha de coincidir amb el detectat (imatge vs vídeo).
2. **Obertura real**: Pillow (`verify()` + `load()`, `pillow-heif` per a HEIC) o `ffmpeg -i` (imageio-ffmpeg; no porta `ffprobe`, així que `probe_video` parseja la sortida d'`ffmpeg -i`). Bomba de descompressió (> 80 MP) o JPEG progressiu amb més de 32 passades (`JPEG_MAX_SCANS`; el normal en són unes 10, i cada una recorre tota la imatge encara que ocupi 100 bytes) → `too_large`. També ho és una imatge feta de segments diminuts (més de 200.000 lectures de Pillow, `IMAGE_MAX_READS`: 15 MB de segments buits hi estaven més de 30 s) i un PNG amb més de 4 perfils ICC (cada un pot descomprimir 1 MB).
   **Límit de memòria** (`IMAGE_MAX_DECODE_BYTES`, 320 MB = un PNG de 80 MP; `_bytes_per_pixel`): es mira amb la mida de la capçalera, abans de descodificar, i si no hi cap és `too_large`. En un HEIC, la mida que dona Pillow és la del resultat i es pot falsejar (un retall, una graella o un canal alfa de 80 MP en una foto de 640x480): es fa servir la imatge més gran que cal descodificar, llegida de les caixes del fitxer (`heif_boxes.decoded_pixels`); si la principal, les rajoles o les auxiliars no són HEVC o una graella, o no diuen la mida, és `invalid_type`. Cada format en demana una quantitat diferent per píxel, així que el màxim de píxels és:

   | Format | Bytes per píxel | Màxim |
   |---|---|---|
   | JPEG normal (una passada), PNG | 4 | 80 MP |
   | JPEG en diverses passades (progressiu) | 3 (4:2:0), 6 (4:4:4), 8 (CMYK) | 80, 53 i 40 MP |
   | HEIC 4:2:0 (el dels mòbils) o en gris, sense transparència | 6 | 53 MP |
   | HEIC 4:2:2 o 4:4:4 · amb transparència | 12 · 16 | 26 · 20 MP |
   | WebP | 16 | 20 MP |

   L'app envia WebP de 2048 px (uns 4 MP com a màxim); només envia l'original si no el pot comprimir. També es rebutja un costat de més de 65.535 px.
3. **Imatge**: `DateTimeOriginal`(+`OffsetTimeOriginal`) → `taken_at` (una data impossible és `null`, no un rebuig); **reducció a 2048 px abans de res més** (512 px l'avatar), perquè cada còpia a mida original d'una imatge de 80 MP són centenars de MB: un JPEG es descodifica ja a 1/2, 1/4 o 1/8 (com a mínim 1,5 vegades la mida final) i el canvi a RGB(A) i la reducció es fan per franges (`_resized`), de manera que a mida original només hi ha la imatge descodificada. Pic mesurat del procés per sobre de la base, a 80 MP (abans → ara): JPEG 445 → 125 MB, JPEG CMYK 764 → 125, PNG RGBA 764 → 397, PNG gris amb transparència 1.084 → 397, PNG amb paleta 844 → 157; al seu màxim: WebP 338 MB, HEIC 386, JPEG progressiu 371 i, el pitjor, un CMYK progressiu quadrat de 37 MP, 451. El pHash varia 0–4 bits respecte del d'abans (0–2 excepte en avatars amb transparència; imatges generades, la moderació en tolera 6); `ImageOps.exif_transpose`, còpia només amb píxels (`_strip_metadata`), WebP q80 `method=4` (dos terços de la CPU d'una foto; `method=2` en gasta la meitat, però amb textura perd 0,5-0,9 dB de PSNR, i a q85 encara 0,3-0,5 dB amb un 16-28 % més de bytes) + miniatura 400 px, blurhash (4×3) i pHash de la imatge reduïda, i sha256 de l'original per a moderació. El pHash és el d'`imagehash.phash`, bit a bit, però amb la DCT compilada de SciPy carregada a part (`_scipy_dct`): importar SciPy sencer costava 0,5 s de CPU (uns 5 s a Render) i 36 MB a la primera foto de cada arrencada. Si el pHash no es pot calcular → `processing_error` (fail-closed); el blurhash és cosmètic i pot ser `null`.
4. **Vídeo**: remux sense recodificar `-map 0:v:0 -map 0:a? -c copy -map_metadata -1 -map_chapters -1 -fflags +bitexact -fs 55 MB (-movflags +faststart)`; `creation_time` → `taken_at`; pòster = primer fotograma → WebP 400 px. **El fotograma surt d'ffmpeg ja reduït a 2048 px** (filtre `scale`; fins a 2048 px no es toca), així Python no en té mai cap còpia a mida original; `width`/`height` són els del vídeo (els escriu `showinfo`, amb la rotació aplicada). El pHash d'un vídeo de fins a 2048 px és idèntic al d'abans; per sobre (4K, 8K) pot variar 0–2 bits (mesurat amb 6 vídeos generats; la moderació en tolera 6). Fotogrames de > 80 MP → `invalid_type` (`-max_pixels` a les tres crides, abans de descodificar). ffmpeg descodifica amb un sol fil (`-threads 1`): amb un vídeo 8K el seu pic de memòria passa d'1,2 GB a 250 MB, i el pòster és idèntic. Un vídeo que en refer-lo passa de 55 MB (`REMUX_MAX_BYTES`) és `too_large`: un MP4 de 4 MB que apunta moltes vegades als mateixos bytes se'n podia publicar un de 400 MB. Les tres crides comparteixen un termini de 10 s (`FFMPEG_TIMEOUT_SECONDS`) → `processing_error`. ffmpeg no hereta l'entorn del servei (només `PATH` i `SYSTEMROOT`), i del text que escriu, que porta les metadades del fitxer, només se'n guarda el primer MB (la resta es llegeix i es descarta) i s'analitza amb expressions ancorades a l'inici de línia.

## Retirat: multipart antic
Els camins multipart antics (`POST /api/refuges/{id}/media/`, `PATCH /api/users/{uid}/avatar/`, `files[]` a `POST`/`PATCH /api/experiences/`) s'han eliminat; ara responen **405** (les experiències només accepten JSON) **[FET]**. `apps.uploads.services.process_and_publish` només el crida `confirm_upload_intents`. El `MediaUploadController` i l'`UploadIntentDAO` de Firestore ja no existeixen.

## Purga d'intents caducats (job horari)
`python manage.py purge_upload_intents` (`apps/uploads/management/commands/purge_upload_intents.py`) crida `services.purge_expired_intents`: `DELETE` dels intents amb `expire_at < now()` (qualsevol estat) en **lots de 1.000** (`DELETE … WHERE id = ANY(ARRAY(SELECT … ORDER BY expire_at LIMIT n FOR UPDATE SKIP LOCKED)) RETURNING quarantine_key`: dues execucions alhora, o una confirmació en curs d'un intent caducat, no s'esperen ni es trepitgen), cada lot en la seva transacció amb `system_context()` (no hi ha usuari: `intents_delete` només deixa el sistema), fins que no en queden; escriu «Intents de pujada purgats: N». Si falla, `CommandError` (sortida != 0, com D28). **Abans del `COMMIT` de cada lot n'esborra els fitxers de `quarantine/`** (una petició `DeleteObjects`; que no existeixin no és un error): cobreix els abandonats i els que algú ha tornat a pujar amb la mateixa URL després de confirmar, sense dependre del lifecycle del bucket. Si la fila desapareix abans (cascada), els esborren `delete_user` i `delete_experience`; els d'un refugi esborrat, només el lifecycle ([TECH_DEBT PR5](../TECH_DEBT.md)). Si R2 falla, el lot es desfà, la comanda surt amb error i la propera execució ho repeteix; els lots anteriors queden fets. Per això, si hi ha intents per purgar, necessita les variables `R2_*`. **La crida `process-visits.yml`, però només amb la variable `PURGES_ENABLED`** ([TECH_DEBT R18](../TECH_DEBT.md)); mentrestant els intents caducats només ocupen files, i un `confirm` d'un intent caducat ja respon `missing_object` **[FET]**.

## Diagrama — esborrar (PostgreSQL, `apps/refuges`)

> **Migrat (chunk 2; la pujada, al chunk 7).** L'esborrat d'un mitjà és `services.delete_media` (fila de `refuges.refuge_media` + fitxers a R2) i la llista és `selectors.get_refuge_media`. Com que la pujada també escriu a `refuge_media`, els mitjans nous (d'experiència inclosos) hi surten i s'hi poden esborrar; esborrar un mitjà d'una experiència no toca l'experiència.

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant V as RefugeMediaDetailAPIView
    participant SV as services.delete_media
    participant DB as PostgreSQL (rol app + RLS)
    participant R2 as R2MediaService

    C->>V: DELETE /api/refuges/{id}/media/{key}/
    V->>SV: delete_media(refuge_id, key, actor_uid, is_admin)
    SV->>DB: SELECT del mitjà (la RLS només el deixa veure si és visible, propi o admin)
    alt no existeix
        SV-->>C: 403 (no admin) / 404 (admin)
    else no és l'autor ni admin
        SV-->>C: 403
    end
    SV->>DB: savepoint (transaction.atomic dins ATOMIC_REQUESTS) · DELETE FROM refuge_media WHERE key
    SV->>R2: delete_file(key) → bool
    alt False (o excepció)
        SV->>DB: ROLLBACK TO SAVEPOINT (la fila es conserva)
        SV-->>C: 500 {"error":"Error en esborrar el fitxer a R2","error_id"}
    end
    SV->>R2: delete_best_effort(thumb_key) (si falla: orfe + warning)
    SV->>SV: audit_logs media.delete
    SV-->>C: 200 {success, message, key}
```

## Passos
- Intents/confirm: `apps/uploads/services.py`: `create_upload_intents` → `confirm_upload_intents` → `_confirm_one` → `process_and_publish` → `_publish_refuge_media` / `_publish_avatar`; bloqueig per moderació `_handle_moderation_block` → `apps.moderation.services.register_upload_block`; purga `purge_expired_intents`. Vistes: `apps/uploads/views.py`; entrada: `apps/uploads/serializers.py`.
- Concurrència: `confirm_upload_intents` bloqueja primer (`FOR UPDATE`, `_lock_intents`) **tots** els intents propis de la petició en ordre de PK i en una sola consulta (evita *deadlocks* entre `[a, b]` i `[b, a]`): dues confirmacions simultànies del mateix intent es serialitzen (la segona veu `confirmed` i és idempotent) en lloc de publicar dos mitjans; el bloqueig dura fins al final de la petició (`ATOMIC_REQUESTS`).
- Idempotència (`_confirm_one`): un intent `confirmed` reconstrueix el `MediaItem` des de `result_key` (`_existing_item`; `None` → `missing_object` si el mitjà s'ha esborrat o l'avatar s'ha substituït); un `failed` retorna el seu `failure_reason`; un `pending` caducat (`expire_at < now()`) és `missing_object`; un `pending` sense objecte a R2 és `missing_object` i es pot reintentar.
- **Temps màxim**: passats 10 s de petició (`CONFIRM_START_SECONDS`) no es comença cap fitxer més (es mira abans de baixar-lo i abans de processar-lo): els que queden es responen `retry_later` i segueixen `pending`, i els ja publicats es desen amb el `COMMIT` normal. L'últim fitxer començat té límit propi (10 s d'ffmpeg, o una imatge de 80 MP, fins a uns 11 s mesurats en un portàtil), de manera que, si R2 respon amb normalitat, la petició acaba abans dels 30 s de gunicorn. Un fitxer que triga més de 10 s a baixar d'R2 sempre respon `retry_later`: el client ha de posar un màxim als reintents. Els intents ja resolts no gasten temps: es poden reenviar tots els ids del lot.
- **Res no s'esborra abans del `COMMIT`**: `quarantine/` i l'avatar substituït s'esborren amb `transaction.on_commit(robust=True)`. Si la petició s'avorta (timeout, worker mort), la transacció es desfà, els originals hi són i el client pot tornar a confirmar; un error de xarxa en aquest esborrat no canvia la resposta. Els fitxers publicats d'una petició avortada sí que queden orfes a R2 ([TECH_DEBT I1](../TECH_DEBT.md)).
- La moderació s'executa en un savepoint: un error de SQL només fa fallar aquell fitxer (`processing_error`).
- Una fallada de la BD en publicar (`INSERT`) no és un 500: desfà els fitxers d'R2 i l'intent queda `failed: processing_error`. Els errors inesperats són 500 `{error, error_id}` amb «Error en crear els intents de pujada» / «Error en confirmar les pujades».
- R2: `generate_presigned_put_url`, `head_object`, `get_object_bytes`, `put_bytes`, `delete_best_effort`, `build_media_key` (`apps/uploads/media/r2_media_service.py`).
- Les rutes `GET/DELETE /refuges/{id}/media/…` són a `apps/refuges/urls.py` (UUID de refugi; un id que no és UUID → 404). No hi ha cua d'R2 (`media_deletion_queue` no s'ha implementat, D40, TECH_DEBT R16): els services esborren el fitxer directament.
- Llistat: `RefugeMediaListAPIView` (`apps/refuges/views.py`) — registra l'accés a `audit_logs` (`media.list`); esborrat: `audit_logs` `media.delete` des de `services.delete_media`. Auditoria de les pujades (`audit.audit_logs`, `apps/audit`): `media.upload_intent`, `media.upload_confirm` (també l'avatar).

## Errors
| Cas | HTTP |
|---|---|
| Validació de l'intent (tipus, mida, > 10 fitxers, `rights_confirmed` ≠ true, target sense id, avatar amb ≠ 1 fitxer o vídeo) | 400 `{error: 'Dades invàlides', details}` |
| `refuge_id` del cos ≠ el de l'experiència | 400 `{error}` |
| Sense perfil / usuari bloquejat / edat no confirmada / no és el creador de l'experiència | 403 `profile_required` / `user_blocked` / `age_not_confirmed` / `not_owner` |
| Refugi o experiència no trobats (o ids que no són UUID) | 404 `{error: 'Refugi not found'}` / `{error: 'Experience not found'}` |
| Més de 40 intents `pending` sense caducar per a l'usuari, comptant els fitxers de la petició (decisió del PO, 27/10; els `confirmed`/`failed`/caducats no compten) | **429** `{error, code: 'too_many_pending_uploads', message}`; no es crea res ni se signa cap URL **[FET]** |
| Fitxer rebutjat o inexistent en confirmar | 200 amb `failed[].reason` |
| Error inesperat (BD, signatura R2) | 500 `{error, error_id}` |
| `POST`/`PATCH` a `/api/refuges/{id}/media/` o `/api/users/{uid}/avatar/` | 405 |
| Media inexistent o d'un altre usuari (DELETE) | **403** (no 404) per a no-admins; **404** per a admins |
| R2 no pot esborrar (DELETE) | 500 `{error:'Error en esborrar el fitxer a R2', error_id}` i la fila es conserva (rollback del `savepoint`) |

## Gotchas i bugs
- Els textos d'error es mantenen tal com eren: `'Refugi not found'` a les pujades i `'Refuge not found'` a experiències (D38). El `upload_id` és un UUID v7 demanat a la BD abans de signar la URL (`SELECT uuidv7() FROM generate_series`), perquè `bulk_create` no recupera els PK de `db_default` (GOTCHAS #48) **[FET]**.
- Les FK de `refuge_media` i d'`upload_intents` són diferides: `_publish_refuge_media` fa `SET CONSTRAINTS ALL IMMEDIATE` dins del savepoint perquè un refugi o una experiència esborrats alhora siguin un error controlat i no un 500 al `COMMIT` **[FET]**.
- El processament és **síncron** dins la petició de `confirm` (1 worker a Render): un lot lent respon `retry_later` per als fitxers que no hi caben, però mentre dura (fins a uns 25 s) el worker no atén ningú més — vegeu [TECH_DEBT I1](../TECH_DEBT.md) **[FET]**.
- Totes les pujades exigeixen `IsAgeConfirmed` (ja no hi ha camins que l'esquivin) **[FET]**.
- La clau del DELETE es decodifica **una sola vegada** (la decodifica Django; la vista ja no fa `unquote`): `%2561.webp` no és un àlies de `a.webp` **[FET]** (`apps/refuges/tests/integracio/test_security.py`).
- Swagger documenta 204 per al DELETE però retorna 200 **[FET]**.
- Configuració necessària al bucket (CORS per a PUT, lifecycle de `quarantine/`): [integrations/cloudflare-r2.md](../integrations/cloudflare-r2.md).
