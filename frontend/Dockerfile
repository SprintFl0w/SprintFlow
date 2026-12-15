# syntax=docker/dockerfile:1.7
# SprintFlow web tier — builds the SPA (bun) and serves it with caddy.
# Build from the repo root:  docker build -f frontend/Dockerfile -t sprintflow-web ./frontend
#
# Routes: /api,/ws,/static,/schema,/user/oauth2 → app:8000; everything else →
# the SPA with index.html fallback (deep links work).

FROM oven/bun:1 AS js-build
WORKDIR /src
COPY package.json bun.lock ./
RUN bun install --frozen-lockfile
COPY . .
ENV VITE_DEV_MODE=false
RUN bun run build

FROM caddy:2-alpine AS web
COPY --from=js-build /src/build /srv/dist
COPY Caddyfile.selfhost /etc/caddy/Caddyfile
EXPOSE 80
