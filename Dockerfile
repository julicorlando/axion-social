# syntax=docker/dockerfile:1.7
# ---------- Etapa 1: assets (Tailwind compilado localmente + bibliotecas JS) ----------
FROM node:22-alpine AS assets
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund --ignore-scripts
COPY assets ./assets
COPY static ./static
COPY templates ./templates
COPY apps ./apps
COPY scripts/build_assets.sh ./scripts/build_assets.sh
RUN sh scripts/build_assets.sh

# ---------- Etapa 2: aplicação ----------
FROM python:3.12-slim-bookworm AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.settings \
    MEDIA_ROOT=/app/media
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg curl postgresql-client libjpeg62-turbo fonts-noto-color-emoji \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system axion && useradd --system --gid axion --home /app axion
WORKDIR /app
COPY requirements ./requirements
RUN pip install -r requirements/production.txt
COPY . .
COPY --from=assets /build/static/css ./static/css
COPY --from=assets /build/static/vendor ./static/vendor
RUN SECRET_KEY=build-only DEBUG=0 python manage.py collectstatic --noinput -v0 \
 && mkdir -p /app/media /app/backups \
 && chown axion:axion /app \
 && chown -R axion:axion /app/media /app/backups /app/staticfiles \
 && chmod +x docker/entrypoint.sh scripts/*.sh
USER axion
EXPOSE 8000
ENTRYPOINT ["docker/entrypoint.sh"]
CMD ["web"]
