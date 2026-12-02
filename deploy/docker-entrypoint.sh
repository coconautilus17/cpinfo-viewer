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
  # Contents written by a different account (an earlier run, a sudo copy) would break uploads: hand them over.
  if ! setpriv --reuid="$uid" --regid="$gid" --clear-groups sh -c 'for d in /data /data/cpinfos /data/tmp /data/inbox; do [ ! -e "$d" ] || [ -w "$d" ] || exit 1; done'; then
    echo "cpinfo-viewer: /data has files owned by another account; giving them to $uid:$gid" >&2
    chown -R "$uid:$gid" /data
  fi
  # The global profile folder: a mount owned by root (a clone made with sudo, a copy from another machine) would
  # leave the shared profile read-only in the browser. Hand it to the same account, as for /data.
  g=${CPV_GLOBAL_DIR:-}
  if [ -n "$g" ] && [ -d "$g" ] && ! setpriv --reuid="$uid" --regid="$gid" --clear-groups sh -c \
      '[ -w "$1" ] || exit 1; for f in "$1"/*; do [ ! -e "$f" ] || [ -w "$f" ] || exit 1; done' _ "$g"; then
    echo "cpinfo-viewer: the global profile folder $g is not writable by $uid:$gid; giving it to that account" >&2
    chown -R "$uid:$gid" "$g" || echo "cpinfo-viewer: could not change $g; the global profile stays read-only" >&2
  fi
  exec setpriv --reuid="$uid" --regid="$gid" --clear-groups env HOME=/data "$@"
fi
exec "$@"
