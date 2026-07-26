FROM python:3.12.13-slim-bookworm@sha256:d50fb7611f86d04a3b0471b46d7557818d88983fc3136726336b2a4c657aa30b AS wheels

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY requirements.lock ./
RUN python -m pip wheel \
    --require-hashes \
    --wheel-dir /wheels \
    --requirement requirements.lock

FROM python:3.12.13-slim-bookworm@sha256:d50fb7611f86d04a3b0471b46d7557818d88983fc3136726336b2a4c657aa30b AS runtime

ARG DEBIAN_SNAPSHOT=20260726T000000Z

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    DJANGO_SETTINGS_MODULE=flexschools.settings.production \
    PROMETHEUS_MULTIPROC_DIR=/tmp/flexschools-prometheus

# Keep native PDF/font libraries reproducible. Security updates require an
# intentional snapshot/base-digest bump and must still pass the release scan.
RUN sed -i \
        -e "s|https\\?://deb.debian.org/debian-security|https://snapshot.debian.org/archive/debian-security/${DEBIAN_SNAPSHOT}/|g" \
        -e "s|https\\?://deb.debian.org/debian|https://snapshot.debian.org/archive/debian/${DEBIAN_SNAPSHOT}/|g" \
        /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Check-Valid-Until=false update \
    && apt-get install --yes --no-install-recommends \
        ca-certificates \
        fonts-dejavu-core \
        libharfbuzz0b \
        libpango-1.0-0 \
        libpangoft2-1.0-0 \
        shared-mime-info \
    && rm -rf /var/lib/apt/lists/* \
    && addgroup --system flexschools \
    && adduser --system --ingroup flexschools --home /app flexschools

WORKDIR /app
COPY requirements.lock ./
COPY --from=wheels /wheels /wheels
RUN python -m pip install \
    --no-index \
    --find-links=/wheels \
    --require-hashes \
    --requirement requirements.lock \
    && rm -rf /wheels

COPY --chown=flexschools:flexschools manage.py ./
COPY --chown=flexschools:flexschools apps ./apps
COPY --chown=flexschools:flexschools flexschools ./flexschools
RUN mkdir --mode=0700 --parents /tmp/flexschools-prometheus \
    && DJANGO_SETTINGS_MODULE=flexschools.settings.test \
        python manage.py collectstatic --noinput \
    && chown --recursive flexschools:flexschools \
        /app/staticfiles \
        /tmp/flexschools-prometheus

USER flexschools
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; request=urllib.request.Request('http://127.0.0.1:8000/api/v1/health/live', headers={'Host':'api.flexschools.ng','X-Forwarded-Proto':'https'}); urllib.request.urlopen(request, timeout=3)"]

CMD ["gunicorn", "--config", "python:flexschools.gunicorn", "flexschools.wsgi:application"]
