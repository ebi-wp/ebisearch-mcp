# syntax=docker/dockerfile:1

# The benchmark dashboard as an image: the page built by
# `python -m benchmarks.dashboard --out benchmarks/dashboard/image/site`, served
# by nginx as a non-root user. Only static files: no Python, no build tools.
# Build it from this folder, which is also the whole build context.
FROM nginxinc/nginx-unprivileged:1.31.7-alpine

# The operating system's latest security updates, then back to nginx's own
# non-root user (101).
USER root
RUN apk upgrade --no-cache
USER 101

# Owned by root and only readable by nginx, so nothing can change the page.
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY site/ /usr/share/nginx/html/

EXPOSE 8080
