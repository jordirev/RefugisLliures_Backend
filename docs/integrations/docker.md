# Integració — Imatge Docker i servidor d'Oracle

> **[FET]** comprovat al codi o executat · **[NO VERIFICAT]** depèn de configuració externa.

## Imatge (`Dockerfile`) [FET]
- Dues etapes sobre `python:3.14-slim-trixie`: les dependències s'instal·len en un virtualenv i la imatge final hi afegeix `libgdal36` (porta GEOS i PROJ). `ffmpeg` ja ve dins d'`imageio-ffmpeg`.
- S'executa amb un usuari sense privilegis (`app`, UID 1000), i `collectstatic` i la compilació del codi (`compileall`) es fan en construir-la.
- `.dockerignore` en deixa fora `env/`, `.env*`, `.git/`, `docs/` i els tests: **la imatge no porta cap secret**.
- El `HEALTHCHECK` només obre el port. No crida `/api/health/`, que consulta Postgres i no deixaria adormir Neon.
- **No aplica migracions**: es fan a part amb `python manage.py migrate --database=migrator` ([neon.md](neon.md)).

## Variables d'entorn (només noms)
`PRODUCTION=true` ha de ser una variable d'entorn del contenidor. La resta es poden donar també com a variables, o muntant
el fitxer a `/app/env/.env.production` (només lectura):

- Django: `SECRET_KEY`, `DEBUG=False`, `ALLOWED_HOSTS`, `CORS_*`, `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`.
- Darrere del túnel: `TRUST_PROXY_SSL_HEADER=True` i `CSRF_TRUSTED_ORIGINS`.
- `DATABASE_URL_APP` i `FIREBASE_SERVICE_ACCOUNT_KEY`. `DATABASE_URL_MIGRATOR` **no** fa falta al servidor.
- `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT`, `R2_BUCKET_NAME`: **només com a variables d'entorn**, perquè `r2_config.py` no llegeix el fitxer. Sense elles les pujades i les URL de les fotos fallen.

`TRUST_PROXY_SSL_HEADER` només és segur si el port del contenidor no és accessible des de fora: publica'l a `127.0.0.1` o
deixa'l dins la xarxa de Docker, i que hi entri només `cloudflared`.

## CI (`.github/workflows/docker.yml`) [FET]
Construeix la imatge en arm64 (com l'Oracle A1), comprova que no porta secrets ni tests, que carreguen GDAL, HEIC i ffmpeg,
i que arrenca darrere d'un proxy HTTPS. No publica la imatge ni fa servir secrets.
