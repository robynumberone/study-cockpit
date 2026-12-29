#!/usr/bin/env bash
# Pulls the latest image and starts it. If the health check fails, the previous
# version is started again. Called every minute by the systemd timer.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

exec 9>.lock
flock -n 9 || exit 0

# shellcheck source=/dev/null
source ./deploy.conf # sets IMAGE

current=$(cat .current 2>/dev/null || true)
failed=$(cat .failed 2>/dev/null || true)

docker pull --quiet "$IMAGE:latest" >/dev/null
new=$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$IMAGE:latest" |
  grep -F "$IMAGE@" | head -n 1)

[[ $new != "$current" && $new != "$failed" ]] || exit 0

start() {
  export APP_IMAGE=$1
  docker compose up --detach --wait --wait-timeout 120
}

deploy() {
  export APP_IMAGE=$1
  docker compose run --rm migrate && start "$1"
}

echo "New version: $new"
if deploy "$new"; then
  echo "$new" >.current
  # So that running "docker compose" by hand uses the same version
  sed -i '/^APP_IMAGE=/d' .env
  echo "APP_IMAGE=$new" >>.env
  rm -f .failed
  echo "Version is up"
  if [[ -n $current ]]; then
    # Keep the previous version as a fallback and delete anything older.
    docker images --digests --format '{{.Repository}}@{{.Digest}}' "$IMAGE" |
      grep -vxF -e "$new" -e "$current" | grep -v '<none>' |
      xargs -r docker image rm >/dev/null || true
  fi
else
  echo "$new" >.failed
  echo "Version failed to start" >&2
  if [[ -n $current ]]; then
    start "$current"
    echo "Previous version is running again: $current" >&2
  fi
  exit 1
fi
