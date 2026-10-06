# syntax=docker/dockerfile:1
# Next.js web app (standalone output). Build context is `product/`.
#   docker build -f infra/docker/web.Dockerfile -t wms/web:dev .
#
# Reproducible: dependencies come from apps/web/package-lock.json (npm ci).
# Browser JavaScript is delivered to every user and cannot be hidden; the server bundles are minified, without source maps.

ARG NODE_IMAGE=node:22-alpine

FROM ${NODE_IMAGE} AS deps
WORKDIR /app
ENV NPM_CONFIG_UPDATE_NOTIFIER=false NPM_CONFIG_FUND=false NPM_CONFIG_AUDIT=false
COPY apps/web/package.json apps/web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

FROM ${NODE_IMAGE} AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY apps/web/ ./
RUN npm run build
# Code protection (ADR-017): no source maps and no TypeScript sources may reach the image (dependencies excluded).
RUN find .next -name '*.map' -not -path '*/node_modules/*' -delete \
    && if find .next/standalone .next/static \( -name '*.map' -o -name '*.ts' -o -name '*.tsx' \) -not -path '*/node_modules/*' | grep -q .; then \
         echo 'readable web source or source maps in the build output'; exit 1; fi
FROM ${NODE_IMAGE} AS runtime
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
RUN addgroup -S -g 10001 wms && adduser -S -u 10001 -G wms -H -s /sbin/nologin wms
# Nothing needs a package manager at runtime
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /opt/yarn* /usr/local/bin/yarn* 2>/dev/null; true
WORKDIR /app
COPY --from=build --chown=10001:10001 /app/.next/standalone ./
COPY --from=build --chown=10001:10001 /app/.next/static ./.next/static
COPY --from=build --chown=10001:10001 /app/public ./public
USER 10001:10001
EXPOSE 3000
CMD ["node", "server.js"]
