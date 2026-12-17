#!/usr/bin/env bash
set -euo pipefail

# Exercise the producer stall probe's metrics without reaching a broker.
docker run --rm -i --network none --entrypoint sh \
  -e VECTOR_DANGEROUSLY_ALLOW_ENV_VAR_INTERPOLATION=true \
  -e AUTOMQ_TOPIC=demo -e METRICS_ADDRESS=127.0.0.1:9598 \
  "${VECTOR_IMAGE:-timberio/vector:0.64.0-alpine}" -eu <<'SH'
cat >/tmp/test.yaml <<'EOF'
sources:
  synthetic: {type: demo_logs, format: json, interval: 0.1}
  metrics: {type: internal_metrics, scrape_interval_secs: 1}
sinks:
  automq:
    type: kafka
    topic: "${AUTOMQ_TOPIC}"
    bootstrap_servers: "127.0.0.1:9092"
    librdkafka_options: {"test.mock.num.brokers": "1"}
    inputs: [synthetic]
    encoding: {codec: json}
    healthcheck: {enabled: false}
    buffer: {type: disk, max_size: 536870912, when_full: block}
  scrape:
    type: prometheus_exporter
    inputs: [metrics]
    address: "${METRICS_ADDRESS}"
EOF
vector -c /tmp/test.yaml &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
for i in $(seq 1 20); do
  sleep 1
  kill -0 "$pid"
  if wget -qO /tmp/metrics -T 2 "http://$METRICS_ADDRESS/metrics" &&
     grep -q '^vector_buffer_size_bytes{.*component_type="kafka"' /tmp/metrics &&
     grep -q '^vector_component_sent_event_bytes_total{.*component_type="kafka".*} [1-9]' /tmp/metrics; then
    echo 'PASS: Vector interpolation, Kafka disk queue and sent event bytes'
    exit 0
  fi
done
echo 'Missing producer progress metrics' >&2
exit 1
SH
