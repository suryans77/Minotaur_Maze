# syntax=docker/dockerfile:1
#
# Frontend image: the static canvas client served by nginx. Build from the
# REPOSITORY ROOT:
#
#   docker build -f frontend/Dockerfile --target test .                 # JS checks + nginx -t
#   docker build -f frontend/Dockerfile --build-arg BUILD_NUMBER=42 -t frontend:42 .
#
# No npm dependencies and no bundler: three static files. The build number is
# written into index.html (id="build", FR-G-14) at build time, so the page and
# the image tag always agree; the pipeline's smoke test reads it.

ARG NGINX_IMAGE=nginx:1.27-alpine

FROM ${NGINX_IMAGE} AS test
RUN apk add --no-cache nodejs
WORKDIR /src
COPY frontend/package.json ./
COPY frontend/site ./site
COPY frontend/test ./test
COPY frontend/nginx.conf /etc/nginx/nginx.conf
# nginx -t resolves upstream hosts; the game host only exists at run time.
RUN node --check site/game.js \
 && node --check site/input.js \
 && node --test test/*.test.mjs \
 && sed 's/server game:8000;/server 127.0.0.1:8000;/' /etc/nginx/nginx.conf > /tmp/check.conf \
 && nginx -t -c /tmp/check.conf

FROM ${NGINX_IMAGE} AS runtime
COPY frontend/nginx.conf /etc/nginx/nginx.conf
COPY frontend/site/ /usr/share/nginx/html/
ARG BUILD_NUMBER=dev
RUN case "$BUILD_NUMBER" in *[!A-Za-z0-9._-]*) echo "bad BUILD_NUMBER" >&2; exit 1;; esac \
 && sed -i "s/__BUILD__/${BUILD_NUMBER}/g" /usr/share/nginx/html/index.html \
 && grep -q "<code id=\"build\">${BUILD_NUMBER}</code>" /usr/share/nginx/html/index.html
USER 101
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
# Skip the image's entrypoint scripts: they rewrite files under /etc/nginx,
# which is read-only here.
ENTRYPOINT ["nginx", "-g", "daemon off;"]
