#!/usr/bin/env bash
# Deploy the latest thermos image on the Pi. Run by hand from the repo checkout:
#   ./deploy/thermos-deploy.sh
#
# Pulls ghcr.io/truncj/thermos:latest (pushed by CI after tests pass). If it differs
# from what's running, restarts thermos on it and health-checks the metrics endpoint.
# If the new image is unhealthy, rolls back to the previous image and remembers the
# bad one so it isn't retried until a newer image is published.
set -euo pipefail

# Defaults to the checkout this script lives in (holds config/ and the data dirs).
DEPLOY_DIR=${THERMOS_DEPLOY_DIR:-$(cd "$(dirname "$0")/.." && pwd)}
IMAGE=${THERMOS_IMAGE:-ghcr.io/truncj/thermos}
CONTAINER=thermos
METRICS_URL=${THERMOS_METRICS_URL:-http://localhost:8080/metrics}
HEALTH_TIMEOUT_S=${THERMOS_HEALTH_TIMEOUT_S:-150}
FAILED_FILE="$DEPLOY_DIR/.thermos-failed-image"

log() { echo "thermos-deploy: $*"; }

# Never run two deploys at once.
exec 9>/tmp/thermos-deploy.lock
flock -n 9 || { log "another deploy is running"; exit 0; }

cd "$DEPLOY_DIR"
if docker compose version >/dev/null 2>&1; then
  compose() { docker compose "$@"; }
else
  compose() { docker-compose "$@"; }
fi

image_id() { docker image inspect -f '{{.Id}}' "$1" 2>/dev/null || true; }

healthy() {
  local deadline=$((SECONDS + HEALTH_TIMEOUT_S))
  while ((SECONDS < deadline)); do
    if [ "$(docker inspect -f '{{.State.Running}} {{.State.Restarting}}' "$CONTAINER" 2>/dev/null)" = "true false" ] \
       && curl -fsS --max-time 5 "$METRICS_URL" 2>/dev/null | grep -q '^heat_status{'; then
      return 0
    fi
    sleep 5
  done
  return 1
}

if ! docker pull -q "$IMAGE:latest" >/dev/null; then
  log "pull failed (offline?); current deployment left alone"
  exit 1
fi

latest=$(image_id "$IMAGE:latest")
running=$(docker inspect -f '{{.Image}}' "$CONTAINER" 2>/dev/null || true)

if [ "$latest" = "$running" ]; then
  log "already running the latest image"
  exit 0
fi
if [ -f "$FAILED_FILE" ] && [ "$(cat "$FAILED_FILE")" = "$latest" ]; then
  log "latest image $latest failed its health check before; not retrying"
  log "to retry anyway: rm $FAILED_FILE"
  exit 0
fi

log "deploying $latest (was ${running:-nothing})"
if [ -n "$running" ]; then
  docker tag "$running" "$IMAGE:previous"
fi

THERMOS_TAG=latest compose up -d "$CONTAINER"

if healthy; then
  log "healthy"
  rm -f "$FAILED_FILE"
  docker image prune -f >/dev/null
  exit 0
fi

log "unhealthy after ${HEALTH_TIMEOUT_S}s; last logs:"
docker logs --tail 50 "$CONTAINER" 2>&1 || true
echo "$latest" > "$FAILED_FILE"

if [ -n "$running" ]; then
  log "rolling back to previous image $running"
  THERMOS_TAG=previous compose up -d "$CONTAINER"
  if healthy; then
    log "rollback healthy"
  else
    log "rollback is unhealthy too; needs attention"
  fi
fi
exit 1
