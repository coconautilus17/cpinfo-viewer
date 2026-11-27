#!/usr/bin/env bash
# Install or update cpinfo-viewer as a systemd service (Ubuntu 22.04+/Debian 12+).
# Run from a checkout:  sudo ./deploy/install.sh     Re-run after `git pull` to update.
# LAN only: never expose port 8460 to the internet. cpinfo files are customer data.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/cpinfo-viewer
DATA=${CPV_DATA_DIR:-/srv/cpinfo-viewer}
ENVF=/etc/cpinfo-viewer.env
GLOBAL="$DATA/global_profile"
PORT=${CPV_PORT:-8460}

[[ $EUID -eq 0 ]] || { echo "Run with sudo: sudo $0" >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 is required (apt install python3)" >&2; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "Python 3.11 or newer is required" >&2; exit 1; }
python3 -c 'import venv, ensurepip' 2>/dev/null \
  || { echo "Installing python3-venv"; apt-get update -qq && apt-get install -y -qq python3-venv; }

id cpinfo &>/dev/null || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin cpinfo
install -d -o cpinfo -g cpinfo -m 750 "$DATA"
install -d -m 755 "$APP"

[[ -x $APP/venv/bin/python ]] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q --upgrade "$REPO"

if [[ -d $REPO/defaults/checkpoint ]]; then
  rm -rf "$APP/defaults" && mkdir -p "$APP/defaults" && cp -r "$REPO/defaults/checkpoint" "$APP/defaults/"
  DEFAULTS_LINE="CPV_DEFAULTS_DIR=$APP/defaults/checkpoint"
else
  DEFAULTS_LINE="# CPV_DEFAULTS_DIR=  (Check Point defaults: private repo only)"
fi

# The shared global profile lives with the data (the service cannot write the checkout). Seed it once;
# never overwrite edits made in the browser, only say when the repo's copy differs.
if [[ ! -d $GLOBAL ]]; then
  install -d -o cpinfo -g cpinfo -m 755 "$GLOBAL"
  cp "$REPO"/cpinfo_viewer/global_profile/* "$GLOBAL"/ 2>/dev/null || true
  chown -R cpinfo:cpinfo "$GLOBAL"
  echo "Seeded the global profile in $GLOBAL"
elif ! diff -q -r -x README.md "$REPO/cpinfo_viewer/global_profile" "$GLOBAL" >/dev/null 2>&1; then
  echo "Note: the global profile on this server ($GLOBAL) differs from the repo's copy."
  echo "  To ship this server's edits:   cp $GLOBAL/*.user.xml $REPO/cpinfo_viewer/global_profile/ && git -C $REPO add cpinfo_viewer/global_profile && git -C $REPO commit -m 'global profile'"
  echo "  To take the repo's version:    sudo cp $REPO/cpinfo_viewer/global_profile/*.user.xml $GLOBAL/ && sudo systemctl restart cpinfo-viewer"
fi

if [[ ! -f $ENVF ]]; then
  cat > "$ENVF" <<CONF
# cpinfo-viewer settings (read by cpinfo-viewer.service). Edit, then: sudo systemctl restart cpinfo-viewer
CPV_DATA_DIR=$DATA
CPV_HOST=0.0.0.0
CPV_PORT=$PORT
CPV_GLOBAL_DIR=$GLOBAL
# CPV_MAX_UPLOAD_BYTES=4294967296
$DEFAULTS_LINE
CONF
  echo "Wrote $ENVF"
else
  if [[ -d $REPO/defaults/checkpoint ]] && ! grep -q '^CPV_DEFAULTS_DIR=' "$ENVF"; then
    echo "$DEFAULTS_LINE" >> "$ENVF"
  fi
  grep -q '^CPV_GLOBAL_DIR=' "$ENVF" || echo "CPV_GLOBAL_DIR=$GLOBAL" >> "$ENVF"
fi

if [[ -d /run/systemd/system ]]; then
  install -m 644 "$REPO/deploy/cpinfo-viewer.service" /etc/systemd/system/cpinfo-viewer.service
  sed -i "s#^ReadWritePaths=.*#ReadWritePaths=$DATA#" /etc/systemd/system/cpinfo-viewer.service
  systemctl daemon-reload
  systemctl enable --now cpinfo-viewer >/dev/null
  systemctl restart cpinfo-viewer
  for _ in $(seq 1 30); do
    curl -sf "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 && break
    sleep 1
  done
  systemctl --no-pager --lines=0 status cpinfo-viewer | head -3
else
  echo "No systemd here: start it with  sudo -u cpinfo env \$(grep -v '^#' $ENVF | xargs) $APP/venv/bin/cpinfo-viewer serve"
fi

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo
echo "cpinfo-viewer: http://${IP:-this-host}:$PORT   (data in $DATA, drop files into $DATA/inbox)"
