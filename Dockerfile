# syntax=docker/dockerfile:1
# Imatge de producció del backend (Django + GeoDjango + gunicorn). Multi-arquitectura: amd64 (Cloud Run) i
# arm64 (Oracle A1). Docs: docs/integrations/docker.md.

ARG PYTHON_VERSION=3.14

# ── 1. builder: instal·la les dependències de Python en un virtualenv ─────────────────────────────────────
FROM python:${PYTHON_VERSION}-slim-trixie AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Només el fitxer de dependències: la capa es reaprofita mentre no canviï.
COPY requirements.txt .
RUN pip install -r requirements.txt

# ── 2. runtime: llibreries de sistema + virtualenv + codi, usuari no root ─────────────────────────────────
FROM python:${PYTHON_VERSION}-slim-trixie AS runtime

# GDAL arrossega GEOS i PROJ (GeoDjango). ffmpeg ja ve dins el wheel d'imageio-ffmpeg.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgdal36 \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 1000 app \
    && useradd --system --uid 1000 --gid app --home-dir /app --shell /usr/sbin/nologin app

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=refugis_lliures.settings \
    PORT=8000

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app . .

# Estàtics (admin, Swagger) dins la imatge; whitenoise els serveix. Sense secrets: els valors per defecte de
# settings.py basten, i TESTING=true (només en aquesta ordre) evita inicialitzar Firebase Admin.
RUN TESTING=true python manage.py collectstatic --no-input \
    && chown -R app:app /app/staticfiles \
    && python -m compileall -q -f --invalidation-mode checked-hash apps refugis_lliures

USER app

EXPOSE 8000

# Comprova només que gunicorn accepta connexions. No crida /api/health/: consulta Postgres i, cada 30 s,
# no deixaria que Neon s'adormís (scale-to-zero).
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import os, socket; socket.create_connection(('127.0.0.1', int(os.environ.get('PORT', '8000'))), 2).close()"

CMD ["gunicorn", "--config", "gunicorn.conf.py", "refugis_lliures.wsgi:application"]
