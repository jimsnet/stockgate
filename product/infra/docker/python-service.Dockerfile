# syntax=docker/dockerfile:1
# One Dockerfile for every Python service. Build context is `product/`.
#   docker build -f infra/docker/python-service.Dockerfile \
#       --build-arg SERVICE_DIR=svc-platform --build-arg APP_MODULE=wms_platform.main:create .
#
# Reproducible: dependencies are installed from each project's poetry.lock.
#
# Code protection (ADR-017): the released image contains NO readable source of our code.
#   * wms-common and the service package are compiled to native extension modules (Nuitka); their .py files are deleted
#   * Alembic migrations ship as bytecode only (alembic `sourceless`)
#   * no pip, Poetry, compilers or sources in the runtime image; the build fails if any of our .py remains

ARG PYTHON_IMAGE=python:3.12-slim

# ---- build tools: compiler + Poetry + Nuitka in their own venv (never shipped) ----------------------------------
FROM ${PYTHON_IMAGE} AS tools
ARG POETRY_VERSION=2.2.1
ARG NUITKA_VERSION=4.2.2
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential patchelf ccache \
    && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/tools && /opt/tools/bin/pip install "poetry==${POETRY_VERSION}" "nuitka==${NUITKA_VERSION}"


# ---- shared library, compiled once and cached for every service --------------------------------------------------
FROM tools AS common-native
COPY packages/wms-common/src /w/src
WORKDIR /w/src
RUN --mount=type=cache,target=/root/.cache/Nuitka --mount=type=cache,target=/root/.ccache \
    /opt/tools/bin/python -m nuitka --module wms_common --include-package=wms_common \
        --output-dir=/w/out --remove-output --no-pyi-file --python-flag=no_docstrings --assume-yes-for-downloads --quiet \
    && ls /w/out


# ---- the service: dependencies, own package compiled -------------------------------------------------------------
FROM tools AS build
ARG SERVICE_DIR
ARG APP_MODULE
ENV POETRY_VIRTUALENVS_CREATE=false \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:/opt/tools/bin:$PATH
RUN python -m venv /opt/venv

# Shared library sources are only needed for Poetry to resolve the path dependency; they are replaced below.
COPY packages/wms-common /src/packages/wms-common
COPY services/${SERVICE_DIR}/pyproject.toml services/${SERVICE_DIR}/poetry.lock /src/services/${SERVICE_DIR}/
WORKDIR /src/services/${SERVICE_DIR}
RUN /opt/tools/bin/poetry install --only main --no-root --no-interaction
COPY services/${SERVICE_DIR}/ /src/services/${SERVICE_DIR}/
RUN /opt/venv/bin/python -m pip install --no-deps --no-cache-dir .

# Replace our packages by compiled modules (site-packages must not keep their sources)
COPY --from=common-native /w/out/ /w/common/
RUN --mount=type=cache,target=/root/.cache/Nuitka --mount=type=cache,target=/root/.ccache \
    set -eu; \
    site=/opt/venv/lib/python3.12/site-packages; \
    module="${APP_MODULE%%.*}"; \
    cd "$site"; \
    /opt/tools/bin/python -m nuitka --module "$module" --include-package="$module" \
        --output-dir=/w/svc --remove-output --no-pyi-file --python-flag=no_docstrings --assume-yes-for-downloads --quiet; \
    rm -rf "$site/wms_common" "$site/$module"; \
    cp /w/common/*.so /w/svc/*.so "$site/"; \
    # no source of ours may remain anywhere in the venv (compiled .so and package metadata only)
    if find "$site" \( -path "*/wms_*/*" -o -name "wms_*.py" \) -name "*.py" | grep -q .; then \
        echo "readable source of our code is still in the image:"; find "$site" -path "*/wms_*" -name "*.py"; exit 1; fi; \
    ls "$site"/wms_*.so

# Alembic: configuration plus migrations as bytecode only (the worker has none)
RUN set -eu; mkdir -p /out; cd /src/services/${SERVICE_DIR}; \
    if [ -f alembic.ini ]; then \
        sed 's/^\[alembic\]$/[alembic]\nsourceless = true/' alembic.ini > /out/alembic.ini; \
        cp -r migrations /out/migrations; \
        /opt/venv/bin/python -m compileall -b -q -f /out/migrations; \
        find /out/migrations -name "*.py" -delete; \
        find /out/migrations -name "__pycache__" -prune -exec rm -rf {} +; \
        ls /out/migrations /out/migrations/versions; \
    fi
# Nothing needs pip at runtime
RUN /opt/venv/bin/python -m pip uninstall -y pip \
    && rm -f /opt/venv/bin/pip /opt/venv/bin/pip3 /opt/venv/bin/pip3.12


FROM ${PYTHON_IMAGE} AS runtime
ARG SERVICE_DIR
ARG APP_MODULE
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/opt/venv/bin:$PATH \
    APP_MODULE=${APP_MODULE}

RUN groupadd --system --gid 10001 wms && useradd --system --uid 10001 --gid wms --no-create-home wms \
    && python -m pip uninstall -y pip setuptools wheel >/dev/null 2>&1; rm -f /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.12; true
COPY --from=build /opt/venv /opt/venv
# Alembic configuration and migrations ship with the image (run by the migrate-* one-shot jobs)
COPY --from=build /out/ /app/
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn \"$APP_MODULE\" --factory --host 0.0.0.0 --port 8000 --no-server-header --proxy-headers --forwarded-allow-ips='*'"]