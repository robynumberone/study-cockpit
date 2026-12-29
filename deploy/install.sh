#!/usr/bin/env bash
# Run once on the server: sudo ./deploy/install.sh ghcr.io/<github-user>/study-cockpit
# Run again whenever compose.yaml or deploy/ changed.
set -euo pipefail

image=${1:?image missing, e.g. ghcr.io/user/study-cockpit}
[[ $image =~ ^ghcr\.io/[a-z0-9-]+/[a-z0-9._-]+$ ]] || { echo "Invalid image (lowercase only): $image" >&2; exit 1; }
[[ $EUID -eq 0 ]] || { echo "Please run with sudo" >&2; exit 1; }

src=$(cd "$(dirname "$0")/.." && pwd)
dir=/opt/study-cockpit

# Owned by root because the timer runs the script as root.
install -d -m 755 "$dir"
install -m 644 "$src/compose.yaml" "$dir/compose.yaml"
install -m 755 "$src/deploy/update.sh" "$dir/update.sh"
echo "IMAGE=$image" >"$dir/deploy.conf"

if [[ ! -f $dir/.env ]]; then
  ip=$(tailscale ip -4)
  name=$(tailscale status --json | python3 -c 'import json, sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
  (umask 077 && cat >"$dir/.env" <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 32)
# Remove DEMO to use the sources below.
DEMO=true
NOTION_TOKEN=
NOTION_COURSES_ID=
NOTION_DEADLINES_ID=
NOTION_TODOS_ID=
CALENDAR_URL=
TIMETABLE_HIDE=
NTFY_TOPIC=study-$(openssl rand -hex 16)
BIND_ADDRESS=$ip
ALLOWED_HOSTS=localhost,127.0.0.1,$ip,$(hostname),$name
EOF
  )
  echo "Generated $dir/.env"
fi

# Docker may start before Tailscale. Without this it could not bind to the address yet.
echo "net.ipv4.ip_nonlocal_bind = 1" >/etc/sysctl.d/90-nonlocal-bind.conf
sysctl --quiet --load=/etc/sysctl.d/90-nonlocal-bind.conf

install -m 644 "$src"/deploy/study-cockpit-update.{service,timer} /etc/systemd/system/
systemctl daemon-reload

# Apply a changed compose.yaml even without a new image
if [[ -f $dir/.current ]]; then
  (cd "$dir" && docker compose up --detach --wait --wait-timeout 120)
fi

systemctl start study-cockpit-update.service
systemctl enable --now study-cockpit-update.timer
echo "Done: http://$(hostname):8010"
