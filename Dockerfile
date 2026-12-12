# html-drop-server daemon image.
#
# Self-contained: the daemon serves everything — including /files/* — over
# plain HTTP. Put your own nginx (TLS terminator) in front and reverse-proxy
# to 127.0.0.1:8765.
#
# Source is stdlib-only; python:3.12 ships stdlib tomllib → zero runtime deps.
FROM python:3.12-slim

ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    XDG_CONFIG_HOME=/data/config

# gosu for the entrypoint's privilege drop: it starts as root, chowns the
# bind-mounted /data to the app uid, then re-execs the daemon as non-root
# `hds`. ./data then works for any host-side owner — no manual chown.
RUN apt-get update \
 && apt-get install -y --no-install-recommends gosu \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY src/html_drop_server /app/src/html_drop_server
COPY docker/entrypoint.sh /app/docker/entrypoint.sh

# Convenience wrapper so `docker exec ... html-drop-server <subcommand>` works
# (docker exec does not go through ENTRYPOINT).
RUN printf '#!/bin/sh\nexec python3 -m html_drop_server "$@"\n' \
        > /usr/local/bin/html-drop-server \
 && chmod +x /usr/local/bin/html-drop-server /app/docker/entrypoint.sh \
 && groupadd --system --gid 1000 hds \
 && useradd --system --uid 1000 --gid hds --no-create-home hds \
 && mkdir -p /data/docroot /data/config \
 && chown -R hds:hds /data

# No USER directive — the entrypoint runs as root just long enough to chown
# /data to uid 1000, then `exec gosu hds` drops to non-root for the daemon.
# The daemon itself never runs as root.
EXPOSE 8765
ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["serve"]
