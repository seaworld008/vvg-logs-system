# VVG · Vector, VictoriaLogs and Grafana

[中文首页](README.md) · [Agent operations](AGENTS.md) · [Manual version review](docs/operations/upgrade.md) · [Nightingale](docker-compose/nightingale/README.md) · [Vector upgrade guide](docs/vector-064-upgrade.md) · [Documentation map](docs/README.md) · [Releases](https://github.com/seaworld008/vvg-logs-system/releases)

Collect Kubernetes or host logs with Vector. Search them in VictoriaLogs through Grafana. Add a durable queue, ClickHouse access analytics or a second independent logging cluster only where your recovery targets require it.

## Try the shortest path

Use Linux, Docker and Python 3. The test creates a private network, writes one synthetic marker through Vector, checks its body through LogsQL on loopback and removes its containers.

```bash
git clone https://github.com/seaworld008/vvg-logs-system.git
cd vvg-logs-system
docker pull timberio/vector:0.64.0-alpine
docker pull victoriametrics/victoria-logs:v1.56.0
python3 scripts/smoke-direct.py
```

| Goal | Start here |
|---|---|
| Host files or Kubernetes CRI | [Deployment](docs/getting-started.md) · [Four Kubernetes routes](docs/log-pipeline-selection.md) |
| Consumer isolation or replay | [AutoMQ](docker-compose/automq/README.md) · [Host inventories](docker-compose/vector/host-automq/README.md) |
| Per-gateway filters, latency and trace drill-down | [Access analytics](docs/access-analytics.md) · [Renderer](docker-compose/vector/access-analytics/README.md) |
| Capacity and disaster recovery | [Sizing](docs/capacity-planning.md) · [HA design](docs/cluster-ha.md) · [Failure drill](docker-compose/victorialogs/cluster-lab/README.md) |

![Gateway dashboard rendered with synthetic data](docs/images/access-overview.png)

[NGINX analytics](docs/nginx-access.md) shares the 13 overview panels and 65 detail panels with both enhanced Gateway profiles. Use `nginx` for one project or `nginx-board` to query approved site and domain pairs across project tables. Unsupported business and device fields stay empty.

The [deployment guide](docker-compose/vector/access-analytics/README.md) covers generated Compose files, per-project metrics ports and local preflight checks across consumers.

One reader owns each file. The optional access route sends credential-filtered diagnostics to VictoriaLogs and selected fields to ClickHouse. Verify masking with your own formats before enabling it. Low-cardinality rollups use exact boundary windows and a strict slow threshold above 1000 ms.

Sharding does not replicate a log. Run the two-cluster drill to see a strict query fail over and the offline replica catch up. The lab shares a host and cannot validate loss of a real availability zone. Most detailed operations guides are in Chinese.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT](LICENSE)
