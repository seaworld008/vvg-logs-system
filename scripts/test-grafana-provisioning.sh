#!/usr/bin/env bash
# Exercise the real combined mounts with a disposable SQLite database.
set -euo pipefail
env_file=$(realpath "$1")
GRAFANA_PLUGINS_DIR=$(realpath "$2")
export GRAFANA_PLUGINS_DIR
work=$(mktemp -d)
project="vvg-provision-${work##*.}"
project=${project,,}
export DOCKER_NETWORK="$project"
export GRAFANA_DATA_DIR="$work/data"
mkdir "$GRAFANA_DATA_DIR"
printf 'networks:\n  vvg-monitoring:\n    internal: true\n' > "$work/internal.yml"
compose=(docker compose -p "$project" --env-file "$env_file"
  -f docker-compose/grafana/docker-compose.yml
  -f docker-compose/grafana/routes/gateway-clickhouse/compose.override.example.yml
  -f "$work/internal.yml")
cleanup() {
  docker rm -f "$project" >/dev/null 2>&1 || true
  docker volume rm "$project" >/dev/null 2>&1 || true
  docker network rm "$project" >/dev/null 2>&1 || true
  rm -rf -- "$work"
}
trap cleanup EXIT
# compose run does not publish the service ports. Only this isolated container has anonymous read access.
"${compose[@]}" run --no-deps -d --pull never --name "$project" -v "$project:/var/lib/grafana" \
  -e GF_AUTH_ANONYMOUS_ENABLED=true -e GF_AUTH_ANONYMOUS_ORG_ROLE=Viewer \
  -e GF_ANALYTICS_REPORTING_ENABLED=false -e GF_ANALYTICS_CHECK_FOR_UPDATES=false grafana >/dev/null
for _ in {1..60}; do
  if docker exec "$project" curl --max-time 3 -fsS http://localhost:3000/api/health >/dev/null 2>&1; then
    for uid in vvg-log-search vvg-clickhouse-gateway; do
      docker exec "$project" curl --max-time 5 -fsS "http://localhost:3000/api/dashboards/uid/$uid" >/dev/null
    done
    echo 'PASS: Grafana provisioned both dashboards on a clean host'
    exit 0
  fi
  sleep 1
done
echo 'Grafana provisioning timed out' >&2
exit 1
