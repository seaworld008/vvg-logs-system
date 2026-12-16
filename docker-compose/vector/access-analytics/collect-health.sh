#!/usr/bin/env bash
# Host-local bridge. Publish bounded numeric gauges only, never SQL or event payloads.
set -euo pipefail
umask 077
cd /data/automq/secrets/victoriametrics
query() {
  timeout 12 docker exec clickhouse clickhouse-client --user healthcheck --query "$1"
}
metrics() {
  local project table age errors parts ms
  for project in saas store; do
    case "$project" in
      saas) table=gateway_access ;;
      store) table=store_gateway_access ;;
    esac
    age=$(query "SELECT if(count()=0,3600,greatest(0,dateDiff('second',max(createdtime),now()))) FROM gateway_logs.$table WHERE timestamp>now()-3600")
    errors=$(query "SELECT countIf(status!='Ok') FROM system.asynchronous_insert_log WHERE database='gateway_logs' AND table='$table' AND event_time>=now()-300")
    parts=$(query "SELECT count() FROM system.parts WHERE database='gateway_logs' AND table='$table' AND active")
    printf 'vvg_access_age_seconds{project="%s"} %s\n' "$project" "$age"
    printf 'vvg_access_insert_failures_5m{project="%s"} %s\n' "$project" "$errors"
    printf 'vvg_access_parts{project="%s"} %s\n' "$project" "$parts"
  done
  ms=$(query "SELECT if(count()=0,0,round(quantile(0.95)(query_duration_ms))) FROM system.query_log WHERE user='grafana_reader' AND event_time>=now()-300 AND type='QueryFinish'")
  printf 'vvg_access_query_p95_ms %s\n' "$ms"
  printf 'vvg_access_disk_free_ratio %s\n' "$(query "SELECT round(free_space/total_space,5) FROM system.disks WHERE name='default'")"
  printf 'vvg_access_check_time_seconds %s\n' "$(date +%s)"
}
values=$(metrics)
[[ $(grep -Ec '^vvg_access_[^ ]+ [0-9]+([.][0-9]+)?$' <<<"$values") == 9 ]]
printf 'user = "%s:%s"\n' "$(cat username)" "$(cat password)" | curl --fail --silent --show-error --max-time 8 --config - --data-binary "$values" http://127.0.0.1:8428/api/v1/import/prometheus
