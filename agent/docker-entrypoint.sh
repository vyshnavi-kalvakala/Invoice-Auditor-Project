#!/bin/sh
set -e

# The data folder is a bind mount, so its ownership comes from the host.
# Start as root, make /app/data writable by appuser, then drop privileges.
if [ "$(id -u)" = "0" ]; then
  mkdir -p /app/data
  chown -R appuser:appuser /app/data
  exec setpriv --reuid=appuser --regid=appuser --init-groups "$@"
fi

exec "$@"
