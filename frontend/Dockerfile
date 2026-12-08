# syntax=mirror.gcr.io/docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Build with the backend directory as a named context, for the committed OpenAPI contract:
#   docker build --build-context backend=backend frontend
# Local development: `next dev` with hot reload, source synced by `docker compose up --watch`.
FROM mirror.gcr.io/library/node:26-alpine@sha256:454d0b047f8c94058fee4e5c4c05c6ff84eb61989321c334cbb6f343f295a9eb AS dev
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /src/frontend
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
# Node 25+ no longer bundles corepack: install the pnpm that packageManager names.
RUN npm install -g --no-fund --no-audit "$(node -p 'require("./package.json").packageManager')"
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY . .
# openapi-ts reads ../backend/openapi.json, the same relative path as in the repo.
COPY --from=backend openapi.json /src/backend/openapi.json
CMD ["pnpm", "dev", "--hostname", "0.0.0.0"]

FROM dev AS build
RUN pnpm build && mkdir -p public

# Release image: Next standalone server only, non-root.
FROM mirror.gcr.io/library/node:26-alpine@sha256:454d0b047f8c94058fee4e5c4c05c6ff84eb61989321c334cbb6f343f295a9eb AS prod
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
ARG APP_VERSION=dev
ARG APP_REVISION=dev
ENV ZIF_APP_VERSION=$APP_VERSION \
    ZIF_APP_REVISION=$APP_REVISION
WORKDIR /app
COPY --from=build --chown=node:node /src/frontend/.next/standalone ./
COPY --from=build --chown=node:node /src/frontend/.next/static ./.next/static
COPY --from=build --chown=node:node /src/frontend/public ./public
COPY --from=build /src/frontend/licenses ./licenses
USER node
EXPOSE 3000
CMD ["node", "server.js"]
