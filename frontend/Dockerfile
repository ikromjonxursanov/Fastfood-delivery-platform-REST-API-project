# syntax=docker/dockerfile:1

# ------------------------------------------------------------------ build
FROM node:20-alpine AS builder

WORKDIR /app

# Copy the manifests first so `npm ci` is cached until a dependency actually
# changes — a source edit should not reinstall 200 packages.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# VITE_* values are inlined at build time, not read at runtime: a SPA has no
# server-side environment. Same-origin by default, so nginx serves the app and
# proxies /api to Django and no CORS is involved at all.
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL

RUN npm run build


# ---------------------------------------------------------------- runtime
FROM nginx:1.27-alpine AS runtime

COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

# nginx:alpine ships an unprivileged `nginx` user; the master still needs to
# bind the port, so the image drops privileges for the workers (nginx does this
# itself via the `user` directive in the base image's nginx.conf).
EXPOSE 80

HEALTHCHECK --interval=30s --timeout=4s --start-period=10s --retries=3 \
    CMD wget --spider -q http://localhost/ || exit 1
