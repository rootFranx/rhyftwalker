# Pinned by digest, so a rebuild uses the same system. Update it deliberately.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
# iproute2: `ip`, which the local interface collector reads.
# postgresql-client-16: pg_dump and pg_restore of the server's own version,
# from PostgreSQL's repository, whose key Debian packages.
RUN apt-get update \
    && apt-get install -y --no-install-recommends iproute2 ca-certificates postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --require-hashes -r requirements.txt
RUN printf '#!/bin/sh\nexec python -m app.cli "$@"\n' > /usr/local/bin/rhyftwalker \
    && chmod 755 /usr/local/bin/rhyftwalker \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin rhyftwalker

# Tests, type checking and lint. Never part of what is deployed.
FROM base AS test
COPY requirements-dev.txt ./
RUN pip install --require-hashes -r requirements-dev.txt
COPY . .
USER rhyftwalker
CMD ["pytest", "-q"]

FROM base AS runtime
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER rhyftwalker
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=4 \
    CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=4)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", \
     "--timeout-graceful-shutdown", "3"]
