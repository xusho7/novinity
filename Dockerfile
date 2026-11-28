# syntax=docker/dockerfile:1
FROM python:3.11-slim-bookworm@sha256:0f6686ddd2ccdb042d2b5b15f1cc6f015b2fdf5dc159fcccd9d4ad9d70904898 AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libgomp1 \
    && rm -rf /var/lib/apt/lists/*

FROM base AS dependencies
COPY docker/requirements-linux-amd64.lock /tmp/requirements.lock
RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip --isolated install --no-cache-dir --only-binary=:all: \
        --require-hashes --index-url https://pypi.org/simple -r /tmp/requirements.lock \
    && /opt/venv/bin/python -m pip check

FROM base AS model
COPY docker/gliner-model.json docker/stage_model.py /build/
RUN python /build/stage_model.py /build/gliner-model.json /opt/gliner-cache

FROM base AS runtime
ENV PATH="/opt/venv/bin:${PATH}" \
    NOVINITY_CONTAINER=true \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
RUN groupadd --gid 10001 novinity \
    && useradd --uid 10001 --gid 10001 --create-home novinity
WORKDIR /app
COPY --from=dependencies /opt/venv /opt/venv
COPY --from=model /opt/gliner-cache /opt/gliner-cache
COPY backend/ /app/backend/
RUN test -f /app/backend/api/app.py \
    && find /app/backend -type d -exec chmod 0755 {} + \
    && find /app/backend -type f -exec chmod 0644 {} +
RUN install -d -m 0755 /etc/novinity/certs
COPY --chmod=0444 docker/certs/supabase-ca.pem /etc/novinity/certs/supabase-ca.pem
RUN echo '700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7  /etc/novinity/certs/supabase-ca.pem' | sha256sum -c -
USER 10001:10001
# Fail the build if Linux wheels, the app, or the offline model cannot load.
RUN --network=none python -B -c 'import ssl; ssl.create_default_context(cafile="/etc/novinity/certs/supabase-ca.pem")'
RUN --network=none python -B -c 'from backend.api.app import app; from backend.resume.gliner_privacy import detect; from backend.resume.resume_privacy import get_analyzer; assert app and get_analyzer(); detect("Fictional candidate Taylor Example wrote a Python program.")'
EXPOSE 8000
CMD ["python", "-B", "-m", "uvicorn", "backend.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
