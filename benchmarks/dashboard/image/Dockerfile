# syntax=docker/dockerfile:1

# The benchmark dashboard as an image: the page built by
# `python -m benchmarks.dashboard --out benchmarks/dashboard/image/site`, served
# by nginx as a non-root user. Only static files: no Python, no build tools.
# Build it from this folder, which is also the whole build context.
# Debian-based, not Alpine: on our cluster (kernel 3.10, the runtime's default
# seccomp filter), the Alpine 1.31.7 image's nginx could not write its process
# ID file ("Operation not permitted") and kept restarting; the Debian image
# runs there with the same filter on (tested in dev, 24 Nov 2026).
FROM nginxinc/nginx-unprivileged:1.31.7

# The operating system's latest security updates, then back to nginx's own
# non-root user (101).
USER root
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade --yes --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
USER 101

# Owned by root and only readable by nginx, so nothing can change the page.
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY site/ /usr/share/nginx/html/

EXPOSE 8080
