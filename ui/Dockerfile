# Uses only classic-builder Dockerfile syntax (no BuildKit-only flags such as COPY --chmod),
# because the CI builder runs without BuildKit.

FROM node:24.22.0-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# Unprivileged nginx (runs as uid 101).
FROM nginxinc/nginx-unprivileged:1.30.5-alpine AS runtime
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
# The entrypoint rewrites config.json from env at start-up; only that file is writable.
COPY --from=build --chown=101:101 /app/dist/config.json /usr/share/nginx/html/config.json
COPY docker/40-write-config.sh /docker-entrypoint.d/40-write-config.sh
USER root
RUN chmod 0755 /docker-entrypoint.d/40-write-config.sh
USER 101
EXPOSE 3000
