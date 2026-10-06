# syntax=docker/dockerfile:1
# One Dockerfile for every Python service. Build context is `product/`.
#   docker build -f infra/docker/python-service.Dockerfile \
#       --build-arg SERVICE_DIR=svc-platform --build-arg APP_MODULE=wms_platform.main:create .
#
# Reproducible: dependencies are installed from each project's poetry.lock.

ARG PYTHON_IMAGE=python:3.12-slim

FROM ${PYTHON_IMAGE} AS build
ARG POETRY_VERSION=2.2.1
ARG SERVICE_DIR
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    POETRY_VIRTUALENVS_CREATE=false \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH
RUN python -m venv /opt/venv && pip install "poetry==${POETRY_VERSION}"

# Shared library first: it changes less often than a service.
COPY packages/wms-common /src/packages/wms-common
# Service dependencies from the lock file (cached until pyproject/lock change)
COPY services/${SERVICE_DIR}/pyproject.toml services/${SERVICE_DIR}/poetry.lock /src/services/${SERVICE_DIR}/
WORKDIR /src/services/${SERVICE_DIR}
RUN poetry install --only main --no-root --no-interaction
# Service code, installed as a regular (non-editable) package
COPY services/${SERVICE_DIR}/ /src/services/${SERVICE_DIR}/
RUN pip install --no-deps .
# Alembic files ship with services that own tables; the worker has none, so copy only what exists.
RUN mkdir -p /out && cd /src/services/${SERVICE_DIR} \
    && { [ ! -f alembic.ini ] || cp alembic.ini /out/; } \
    && { [ ! -d migrations ] || cp -r migrations /out/migrations; }


FROM ${PYTHON_IMAGE} AS runtime
ARG SERVICE_DIR
ARG APP_MODULE
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/opt/venv/bin:$PATH \
    APP_MODULE=${APP_MODULE}

RUN groupadd --system --gid 10001 wms && useradd --system --uid 10001 --gid wms --no-create-home wms
COPY --from=build /opt/venv /opt/venv
# Alembic configuration and migrations ship with the image (run by the migrate-* one-shot jobs)
COPY --from=build /out/ /app/
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn \"$APP_MODULE\" --factory --host 0.0.0.0 --port 8000 --no-server-header --proxy-headers --forwarded-allow-ips='*'"]
