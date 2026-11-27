#!/bin/sh
# Start as root only long enough to make /data writable, then run the app unprivileged.
# Runs as the person who owns the checkout: the owner of the mounted global profile folder, else of /data,
# else the image's own user. A /data folder Docker just created (owned by root) is handed to that user, so a
# fresh `docker compose up` works and the global profile stays editable.
set -e
if [ "$(id -u)" = 0 ]; then
  mkdir -p /data
  owner() { [ -e "$1" ] && [ "$(stat -c %u "$1")" != 0 ] && stat -c '%u %g' "$1"; }
  ids=$(owner "${CPV_GLOBAL_DIR:-/nonexistent}" || owner /data || echo "$(id -u cpinfo) $(id -g cpinfo)")
  uid=${ids% *}; gid=${ids#* }
  [ "$(stat -c %u /data)" = 0 ] && chown "$uid:$gid" /data
  exec setpriv --reuid="$uid" --regid="$gid" --clear-groups env HOME=/data "$@"
fi
exec "$@"
