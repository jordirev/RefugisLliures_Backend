# Integració — Cloudflare R2 (S3-compatible)

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Emmagatzema fotos/vídeos de refugis i avatars d'usuari. Bucket **privat**: l'accés de lectura és via URLs GET presignades (1 h) i la pujada nova via URLs **PUT** presignades (10 min) a `quarantine/`.

## Fitxers
| Fitxer | Rol |
|---|---|
| `apps/uploads/media/r2_config.py` | `get_r2_client()` (boto3 `s3`, `region_name='auto'`, `signature_version='s3v4'`, `addressing_style='path'`; connexió 3 s, lectura 10 s, 2 intents: sempre per sota dels 30 s del worker), `get_r2_bucket_name()` |
| `apps/uploads/media/r2_media_service.py` | `R2MediaService(base_path)` + factories, `presign(key)`, `quarantine_key()` / `moderation_hold_key()` |
| `apps/uploads/media/image_processing_service.py` | Processament autoritatiu abans de publicar (vegeu [flux 3](../flows/03-refuge-media-upload.md)) |
| `apps/uploads/media/heif_boxes.py` | Píxels que cal descodificar d'un HEIC, per al límit de memòria |
| `apps/uploads/serializers.py` | `MediaItemSerializer`: la forma **MediaItem** del contracte. Els antics `MediaMetadata`/`RefugeMediaMetadata` (Firestore) s'han eliminat |

## Configuració
Variables (només noms), llegides amb `os.getenv` dins `get_r2_client()`: `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT`, `R2_BUCKET_NAME`. Si en falta alguna → `ValueError("R2 configuration is incomplete...")`. El client es crea una vegada per procés i es comparteix; només es torna a crear si canvien els valors.

On es defineixen **[FET]**:
- Tests: valors falsos a `conftest.py` de l'arrel.
- A Render: **[NO VERIFICAT]** (s'han de configurar al dashboard).

### Configuració del bucket (manual, al dashboard de Cloudflare) **[JA FET]**
1. **CORS** (necessari perquè l'app pugi directament amb PUT i per a l'app web, si n'hi ha):
   ```json
   [
     {
       "AllowedOrigins": ["*"],
       "AllowedMethods": ["PUT", "GET", "HEAD"],
       "AllowedHeaders": ["Content-Type", "Content-Length"],
       "ExposeHeaders": ["ETag"],
       "MaxAgeSeconds": 3600
     }
   ]
   ```
   Les apps natives (React Native) no apliquen CORS, però Expo web i les eines de prova sí. Si es pot, restringeix `AllowedOrigins` als dominis reals.
2. **Lifecycle**: regla *Delete objects* amb prefix `quarantine/` i antiguitat **1 dia** (esborra pujades no confirmades o abandonades). **No** hi posis `moderation-hold/` (evidència retinguda per obligació legal): ja l'esborra `purge_moderation` al cap de 5 anys. El token ha de poder llistar objectes.
3. El bucket ha de continuar **privat** (sense domini públic `r2.dev`). Domini propi + Worker: [guides/cloudflare-domain-csam.md](../guides/cloudflare-domain-csam.md).

Dev vs prod: el codi no distingeix buckets; depèn de `R2_BUCKET_NAME` a cada entorn **[FET]**.

## Prefixos de les claus
| Factory | Prefix | Claus noves | Tipus acceptats (validació prèvia) |
|---|---|---|---|
| `get_refugi_media_service()` | `refugis-lliures/{refuge_id}` | `{uuid}.webp` + `{uuid}_thumb.webp`; vídeo `{uuid}.mp4\|.mov\|.webm` + `{uuid}_thumb.webp` | image/jpeg, jpg, png, webp, heic, heif; video/mp4, quicktime, x-msvideo, webm |
| `get_user_avatar_service()` | `users-avatars/{uid}` | `{uuid}.webp` (512 px, sense miniatura) | només imatges |

La llista blanca **autoritativa** és la d'`image_processing_service` (imatges jpeg/png/webp/heic/heif ≤ 15 MB; vídeos mp4/quicktime/webm ≤ 50 MB), comprovada per magic bytes. AVI ja no s'accepta en publicar (el processament el rebutja amb `invalid_type`).

## API del servei
| Mètode | Comportament |
|---|---|
| `presign(key)` (funció del mòdul) | GET presignat d'1 h; és el que passen les vistes als serializers. Sense res a signar no cal configuració d'R2 |
| `presigner()` (funció del mòdul) | Una funció com `presign` que llegeix la configuració i l'hora un sol cop: per a respostes amb molts enllaços |
| `generate_presigned_url(key, expiration=3600)` | GET presignat (`presigned_get_url`, vegeu [Signatura de lectura](#signatura-de-lectura)) |
| `generate_presigned_put_url(key, content_type, content_length, expiration=600)` | PUT presignat amb `ContentType` i `ContentLength` signats (R2 rebutja un altre tipus o mida) |
| `build_media_key(entity_id, ext, suffix='', media_id=None)` | clau UUID dins del prefix del servei |
| `head_object(key)` / `get_object_bytes(key, max_bytes)` | `None` si no existeix (404/NoSuchKey); `max_bytes` llegeix com a molt `max_bytes+1` |
| `put_bytes(key, data, content_type)` | puja bytes processats amb `Cache-Control: private, max-age=31536000, immutable` |
| `copy_object(src, dst)` | retorna `bool`, no llança (error d'R2 o de xarxa → `False`) |
| `delete_file(key)` | `delete_object`; **retorna False** si falla R2 (`ClientError`) o la xarxa (`BotoCoreError`) — els callers ho comproven |
| `delete_files(keys)` | `delete_objects` en lots de 1.000 → `{deleted, failed}`, no llança; si una petició falla no fa les següents i les claus restants són `failed` |
| `delete_best_effort(keys, what)` | neteja que no ha de fer fallar l'operació (miniatures, `quarantine/`, avatar substituït, rollback): mai llança, els orfes surten al log |

## Fluxos que l'usen
[Fotos de refugi](../flows/03-refuge-media-upload.md) · [Avatar](../flows/02-user-avatar.md) · [Experiències](../flows/08-experiences.md) · [Moderació](../flows/12-media-moderation.md) · esborrat d'usuari i de refugi.

**Chunk 7** [FET]: les pujades (`apps/uploads`) i l'esborrat d'experiències (`apps/experiences/services.py: delete_experience`, claus de `refuge_media` per `experience_id`) criden `delete_files`/`delete_file` comprovant el resultat; si R2 no esborra un fitxer principal es desfà l'esborrat de la fila i la resposta és 500 `{error, error_id}` (D38); una miniatura que falla només queda al log. El job `purge_upload_intents` esborra amb `delete_files` els fitxers de `quarantine/` dels intents caducats, i `delete_experience` i `delete_user` els dels intents que cauen per cascada; el lifecycle d'1 dia n'és la segona xarxa. L'esborrat d'usuari també elimina els fitxers dels mitjans de les seves experiències pujats per altri.

## Estructura del bucket
```
<bucket>/
├── refugis-lliures/{refuge_id}/{uuid}.webp|.mp4|.mov|.webm   publicat (+ {uuid}_thumb.webp)
│                               <nom original>                 items antics (abans de la feature)
├── users-avatars/{uid}/{uuid}.webp                            avatar actual
├── quarantine/{upload_id}                                     pujades directes pendents (lifecycle 1 dia)
└── moderation-hold/...                                        evidència retinguda 5 anys (accés restringit, sense lifecycle)
```

## Signatura de lectura
`presigned_get_url` (`r2_config.py`) dona la mateixa URL que botocore, byte a byte, amb unes 14 vegades menys CPU (4 µs en lloc de 60) **[FET]**. Una resposta pot dur milers d'enllaços i d'un a l'altre només canvia el camí: botocore signa una clau de mostra i la resta de claus del mateix segon en reaprofiten les capçaleres, la *query* i la clau de signatura.
- El signador preparat es desa en memòria per segon, credencials, endpoint, bucket i expiració: quan canvia qualsevol d'aquests valors se'n fa un de nou. No desa cap clau de fitxer ni cap URL.
- Si la signatura pròpia de la mostra no és idèntica a la de botocore (endpoint que botocore reescriu, o una versió nova que signi diferent), totes les URL d'aquella configuració les signa botocore.
- Els tests (`apps/uploads/tests/unitaris/test_fast_presign.py`) ho comparen amb boto3 i amb botocore.

## Gotchas
- `delete_file` no llança: comprova el booleà (els rollbacks del codi ja ho fan des de la feature *images*) **[FET]**.
- Cada hidratació de model (`Refugi.from_dict` del codi legacy; a les apps migrades, els serializers presignen a la resposta amb `media_to_dict`) presigna URLs, **també quan les dades venen de cache** → URL sempre fresca però canviant: el client ha d'usar la **clau** com a `cacheKey` **[FET]**.
- Una URL servida caduca en 1 h; la PUT en 10 min **[FET]**.
- Construir un `R2MediaService` **falla si falta config R2**: crea'l només quan hi hagi alguna clau per tractar (les vistes usen `presign`, que ho fa sol) **[FET]**.
- No pugis `boto3` sense provar `DeleteObjects` contra un bucket que no sigui de producció: les versions noves canvien els *checksums* per defecte **[NO VERIFICAT]**.
- La URL PUT signa `content-length`: el client ha d'enviar exactament la mida declarada a l'intent **[FET]**.

## Estendre el servei
- **Nou format**: afegeix-lo a la llista blanca i als magic bytes d'`image_processing_service`.
- **Nou tipus de media**: nova factory `get_<x>_service()` amb el seu prefix.

## Guia de configuració
[guides/r2-render-setup.md](../guides/r2-render-setup.md) — variables a Render/GitHub/local, bucket privat, CORS, rotació de claus.
