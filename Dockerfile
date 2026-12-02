# syntax=docker/dockerfile:1.7

FROM node:22-alpine AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci || npm install
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HARVESTER_HOST=0.0.0.0 \
    HARVESTER_PORT=8989 \
    HARVESTER_DATA_DIR=/data \
    HARVESTER_PROCESS_ROLE=all \
    HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks

WORKDIR /app
RUN addgroup --system harvester && adduser --system --ingroup harvester harvester \
    && mkdir -p /data && chown harvester:harvester /data

COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY --from=frontend-builder /build/frontend/dist ./frontend/dist

RUN pip install --no-cache-dir .

USER harvester
VOLUME ["/data"]
EXPOSE 8989

ENTRYPOINT ["media-harvester"]
CMD ["serve"]
