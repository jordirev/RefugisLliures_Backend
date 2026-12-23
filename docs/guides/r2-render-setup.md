# Guia — Configurar Cloudflare R2 (Render i local)

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.
> Com l'usa el codi (prefixos de les claus, API del servei, gotchas): [integrations/cloudflare-r2.md](../integrations/cloudflare-r2.md).

## Variables necessàries (només noms)
`R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT` (format `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`), `R2_BUCKET_NAME`. Es llegeixen amb `os.getenv` a `apps/uploads/media/r2_config.py`.

> ⚠️ Mai posis valors reals en fitxers versionats (docs, `render.yaml`).

## 1. Render
1. https://dashboard.render.com/ → servei del backend → pestanya **Environment**.
2. Afegeix les 4 variables `R2_*` → **Save Changes** (Render redesplega sol).
3. Verifica:
   ```bash
   curl https://refugislliures-backend.onrender.com/api/health/
   curl -X POST "https://refugislliures-backend.onrender.com/api/media/upload-intents/"      -H "Authorization: Bearer <firebase-token>" -H "Content-Type: application/json"      -d '{"target":"refuge","refuge_id":"<id>","rights_confirmed":true,"files":[{"content_type":"image/jpeg","size":12345}]}'
   ```
   El health check ja **no** depèn d'R2: torna 503 només si Postgres o Firebase Admin fallen ([flux 11](../flows/11-admin-cache-health.md)), així que ja no serveix per comprovar la config R2; per això cal provar `upload-intents`. La segona crida torna 201 amb `put_url` si el backend pot signar URLs R2 (l'usuari ha de tenir l'edat confirmada); la pujada completa (`PUT` + `confirm`) és al [flux 3](../flows/03-refuge-media-upload.md) **[INFERÈNCIA]**.

## 2. GitHub Actions
El workflow diari (`process-visits.yml`) només fa servir R2 a `purge_upload_intents` (esborra `quarantine/`): abans de crear la variable `PURGES_ENABLED`, defineix les 4 `R2_*` com a *secrets* del repositori.

## 3. Local
Exporta-les a la shell abans de `runserver` (no n'hi ha prou amb `env/.env.development`): vegeu [local-setup.md §3](local-setup.md#3-exportar-les-variables-r2).

## 4. Bucket a Cloudflare
1. https://dash.cloudflare.com/ → **R2** → bucket del projecte.
2. **Public access: desactivat** — el backend serveix URLs presignades d'1 h.
3. **Access keys** amb permisos de lectura/escriptura sobre el bucket.
4. **CORS**: no cal mentre el client només descarregui per URL presignada. Si mai es puja directament des del client:
   ```json
   [{"AllowedOrigins": ["http://localhost:3000", "https://<domini>"],
     "AllowedMethods": ["GET", "PUT", "POST", "DELETE"],
     "AllowedHeaders": ["*"], "ExposeHeaders": ["ETag"], "MaxAgeSeconds": 3600}]
   ```

### 4b. Pujada directa i lifecycle (feature images) [NO VERIFICAT]
- **CORS** del bucket: permetre `PUT`, `GET`, `HEAD` amb headers `Content-Type` i `Content-Length` (JSON a [integrations/cloudflare-r2.md](../integrations/cloudflare-r2.md#configuració-del-bucket-manual-al-dashboard-de-cloudflare-no-verificat)).
- **Lifecycle**: esborrar el prefix `quarantine/` als 1 dia. No apliquis lifecycle a `moderation-hold/`.
- El token d'API de R2 necessita permisos *Object Read & Write* (presigned PUT, HEAD, GET, COPY, DELETE).

## 5. Rotació de credencials
1. Cloudflare: genera noves access keys i **revoca** les antigues.
2. Render i GitHub secrets: actualitza les variables (redesplegament automàtic a Render).
3. Local: torna a exportar-les i reinicia el servidor.

## 6. Monitorització
- **Logs de Render**: filtra per `Error pujant fitxer a R2`, `Error eliminant fitxer de R2`, `Error generant URL prefirmada`. Els missatges d'èxit (`Fitxer pujat correctament`…) són `logger.info` i el logger `api` només mostra `WARNING`+ ([ARCHITECTURE §8](../ARCHITECTURE.md)), així que no hi apareixen **[INFERÈNCIA]**.
- **Cloudflare → bucket → Metrics**: nombre d'objectes, espai, peticions (GET/PUT/DELETE), transferència.

## Problemes habituals
| Símptoma | Causa / solució |
|---|---|
| `R2 configuration is incomplete` | Falta alguna `R2_*` a l'entorn |
| 403 de R2 | Credencials incorrectes, bucket inexistent o key sense permisos |
| La URL d'una foto dona 403 | URL presignada caducada (1 h): torna a demanar el recurs |
| Fitxer a R2 però sense fila a `refuge_media` | Error en confirmar la pujada; revisa logs (`apps/uploads/services.py` intenta desfer-ho, vegeu [TECH_DEBT A4](../TECH_DEBT.md)) |
