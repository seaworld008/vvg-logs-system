![VVG pipeline from Vector collection through VictoriaLogs search to Grafana investigation](docs/images/vvg-pipeline.svg)

# VVG · Log collection, search, analytics and alerting

[![Validation and replay](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml) [![Release](https://img.shields.io/github/v/release/seaworld008/vvg-logs-system)](https://github.com/seaworld008/vvg-logs-system/releases/latest) [![MIT](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE) · [简体中文](README.md) / **English**

**Follow a slow request from the dashboard to its logs, then verify that collection has recovered.** VVG provides Docker Compose and Kubernetes configurations, Grafana dashboards, Nightingale monitoring assets and replay tests. Start with a searchable message. Add buffering, access analytics or a second replica as your failure scenarios demand.

[Quick start](#quick-start) · [Architecture](#architecture) · [Log search](#find-the-request) · [Access analytics](#access-analytics) · [Monitoring](#monitoring-and-alerts) · [Performance](#performance-evidence) · [Documentation](docs/README.md)

## Why VVG

A customer reports a slow checkout, yet the dashboard shows no new errors. Is the service still sending logs? Did one endpoint slow down? Could a spike be delayed traffic arriving from a queue? Start with [collection coverage](docs/service-coverage.md), compare [request latency](docs/access-analytics.md), then check [queue recovery](docs/operations/monitoring.md).

![Grafana log search with project, service, Pod and severity filters, a hits chart and error counts](docs/images/vvg-dashboard-overview.png)

The Grafana search dashboard shows hits by severity. [Follow a request](#find-the-request) or jump to the [historical query measurements](#performance-evidence).

## Quick start

Use Git, Docker Engine and Python 3 on Linux or WSL2. This test needs two images and synthetic input. It runs without Grafana or a cloud account.

```bash
git clone https://github.com/seaworld008/vvg-logs-system.git
cd vvg-logs-system
docker pull timberio/vector:0.64.0-alpine
docker pull victoriametrics/victoria-logs:v1.56.0
python3 scripts/smoke-direct.py
```

The [smoke test](scripts/smoke-direct.py) sends a unique marker through Vector, queries VictoriaLogs over loopback and checks for exactly one matching message with the same body. It removes the temporary containers and network.

```text
PASS: Vector -> VictoriaLogs -> LogsQL (one matching event)
```

Next, [connect a file and Grafana](docs/getting-started.md). Check that a fresh line remains searchable after [file rotation](docs/host-log-rotation-recovery.md).

## Architecture

**Start with direct ingestion.** Assign one reader per file. Vector reconstructs multiline events and normalizes fields. VictoriaLogs stores the message body. Grafana queries it using LogsQL. Introduce a broker only for sources that need independent replay or a longer outage window.

```mermaid
flowchart TB
    H["Host files · CRI"] --> V["Vector · parse and normalize"]
    V -->|Direct| VL[(VictoriaLogs)]
    V -->|Buffered| MQ[AutoMQ]
    MQ --- OBS[(Object storage)]
    MQ --> C[Vector consumer] --> VL
    VL -->|LogsQL results| G["Grafana · log search"]
    VL -->|Fixed tenant| A["vmauth · read-only MCP"]
    classDef source fill:#d5f8ef,stroke:#168675,color:#07382e
    classDef storage fill:#dcecff,stroke:#3276bc,color:#123453
    classDef view fill:#ffedd3,stroke:#cc8127,color:#552e06
    class H,V,C source
    class MQ,OBS,VL storage
    class G,A view
```

Choose **one** production route per source. Preserve source IDs, fingerprints and checkpoints when [switching routes](docs/vector-064-upgrade.md). A full buffer applies backpressure. Files can rotate before collection catches up, and retries can produce duplicates.

| Constraint | Route | Trade-off and acceptance check |
| --- | --- | --- |
| Host files, Java stacks, PHP or NGINX | [Direct Vector ingestion](docker-compose/vector/README.md) | Keep a disk buffer. Check multiline boundaries, event time and rotation. |
| Pod and node churn | [DaemonSets and routing options](docs/log-pipeline-selection.md) | Persist per-node state. Distinguish CRI fragments from application stack traces. |
| Maintenance outlasts local buffering or multiple groups need replay | [AutoMQ and object storage](docs/automq-log-buffer-runbook.md) | Isolate topics, groups and state. Verify offsets and replay duplicates. The single-broker example has no cluster redundancy. |
| Latency by route, domain or business status | [ClickHouse analytics](docs/access-analytics.md) | Allowlist fields. Compare rollups against detail rows for the same time range. |
| A single node runs out of capacity or a zone can fail | [Sharding and replication](docs/cluster-ha.md) | Sharding spreads storage. Surviving a zone failure requires independent complete copies, replicated writes and read failover. |

[Size the deployment](docs/capacity-planning.md) for peak ingestion, tolerable downtime, retention and concurrent queries. Two independent single nodes may suffice for small deployments requiring redundancy. The [two-cluster drill](docker-compose/victorialogs/cluster-lab/README.md) tests failover and catch-up on one host. It cannot establish regional availability.

## Find the request

1. **Narrow the scope.** In the [search dashboard](docs/grafana-victorialogs-log-search-dashboard-guide.md), choose the project, namespace and service. Start with the last 15 minutes. Check hits by level. The detail panel defaults to a maximum of 500 rows. Use statistics for totals.
2. **Compare messages.** Use native Filters for fields. Combine includes, exclusions and AND/OR in the message builder. Editing conditions does not run a query. Apply them to compare trends, counts and details.
3. **Follow the trace.** For messages containing a recognized SkyWalking TID, open Explore, keep the time range and relax the service filter to find downstream failures.

In Explore, select the last 15 minutes and substitute your stream labels and values for these examples. The smoke test only supplies the `job` label.

```logsql
{namespace="demo",container="checkout"} _msg:"timeout"
```

Count the same matches by severity.

```logsql
{namespace="demo",container="checkout"} _msg:"timeout" | stats by (level) count() as hits
```

<details>
<summary>Message builder and native field filters</summary>

![Combine includes and exclusions before applying the filter](docs/images/vvg-message-filter-builder.png)

![Grafana native Filters bar](docs/images/vvg-native-filters-bar.png)

Try whole words for exception names. Substrings also find text inside a word, at a higher scan cost. [Query cookbook](docs/grafana-victorialogs-研发现场日志查询%20&%20过滤手册.md)

</details>

## Operations guides

<details>
<summary>Find deployment, troubleshooting, upgrade and MCP guides</summary>

Most detailed runbooks are in Chinese.

| Task | Guides |
| --- | --- |
| Onboard a service | [File formats](docs/host-log-format-rules.md) · [PHP preflight](docs/php-runtime-preflight.md) · [Project inventory](docker-compose/vector/host-automq/README.md) · [Kubernetes](k8s-deployment/README.md) |
| Investigate gaps | [Service catalog](docker-compose/grafana/service-catalog/README.md) · [Missed rotation](docs/host-log-rotation-recovery.md) · [Ingestion latency](docs/vector-victorialogs-latency-runbook.md) · [Troubleshooting](docs/troubleshooting.md) |
| Upgrade and recover | [Upgrade and rollback](docs/operations/upgrade.md) · [Components and incidents](docs/operations/lessons.md) · [Manual version review](https://github.com/seaworld008/vvg-logs-system/actions/workflows/review-versions.yml) |
| Agent-assisted investigations | [Read-only MCP](docker-compose/mcp-victorialogs/README.md) · [Task entry points](AGENTS.md) · [Operations guide](docs/ai-agent-operations-guide.md) |

</details>

<details>
<summary>Find the instructions and acceptance criteria for an operations task</summary>

From the repository root, use Python 3.10+ in a virtual environment. Replace `performance` with a task from `list`. Version review runs only when requested.

```bash
python3 -m pip install -r scripts/requirements-automq.txt
python3 scripts/ops.py list
python3 scripts/ops.py plan performance
python3 scripts/ops.py check
```

</details>

## Access analytics

**Read once and route two outputs.** The diagnostic path retains context for investigation. The analytics path keeps approved fields for volume, error and latency analysis. Under the [routing contract](docs/access-analytics.md), raw Gateway headers and bodies stay out of AutoMQ and object storage. Masking depends on input format. Inspect serialized output, unknown formats and failure paths, and restrict access to diagnostics.

```mermaid
flowchart TB
    V["Vector · Gateway / NGINX"]
    V -->|Mask credentials| VL[(VictoriaLogs)]
    V -->|Allowlisted fields| MQ[Dedicated AutoMQ topic]
    MQ --> C[Vector consumer] --> CH[(ClickHouse)]
    V -->|Direct · allowlisted fields| CH
    CH -->|Details and rollups| G[Grafana]
    VL -->|Trace context| G
    classDef source fill:#d5f8ef,stroke:#168675,color:#07382e
    classDef storage fill:#dcecff,stroke:#3276bc,color:#123453
    classDef view fill:#ffedd3,stroke:#cc8127,color:#552e06
    class V,C source
    class MQ,CH,VL storage
    class G view
```

![Gateway overview with synthetic volume, success rate, slow requests, percentiles and endpoint rankings](docs/images/access-overview.png)

When P99 rises, compare it with volume, isolate a gateway or site, then inspect individual requests. This screenshot uses synthetic traffic in an isolated Grafana instance. Endpoint calls alone cannot establish completed orders.

- **Counting.** A slow request takes strictly more than 1,000 ms. P95, P99 and unique IP counts are approximate. Each enhanced dashboard contains 13 overview panels and 65 detail panels in eight groups.
- **Scan cost.** Overview queries read detail rows for up to six hours. Longer ranges use five-minute, hourly or Shanghai calendar-day rollups. Partial buckets at both ends read detail rows to preserve the selected interval.
- **Multiple projects.** [NGINX analytics](docs/nginx-access.md) separates writes by project and limits reads to configured sites and domains. See the [JSON format](docker-compose/vector/nginx-access/log-format.conf) and [deployment preflight](docker-compose/vector/access-analytics/README.md).

<details>
<summary>Multi-project NGINX and original Gateway dashboards</summary>

![NGINX dashboard using synthetic traffic across projects and domains](docs/images/nginx-access-overview.png)

The [original 65-panel dashboard](docker-compose/grafana/routes/gateway-clickhouse/README.md) can run independently. [ClickHouse runbook](docs/vector-clickhouse-gateway-runbook.md)

![Original Gateway analytics](docs/images/clickhouse-gateway-overview.png)

</details>

## Monitoring and alerts

Observe the log pipeline independently. For this monitoring option, set up [Nightingale and VictoriaMetrics](docker-compose/nightingale/README.md), select a business group and datasource, then import the applicable dashboards and rules. The parent Compose stack does not install alerts automatically.

```mermaid
flowchart TB
    S["Vector · VictoriaLogs"] --> W["vmagent or Prometheus Agent"]
    B["AutoMQ · if deployed"] --> W
    W -->|Remote write| VM[(VictoriaMetrics)]
    VM --> D["Nightingale dashboards"]
    VM --> N["Nightingale rules · fire and recover"]
    classDef source fill:#d5f8ef,stroke:#168675,color:#07382e
    classDef storage fill:#dcecff,stroke:#3276bc,color:#123453
    classDef view fill:#ffedd3,stroke:#cc8127,color:#552e06
    class S,B,W source
    class VM storage
    class D,N view
```

| Signal | Inspect | Confirm recovery |
| --- | --- | --- |
| Sudden drop in logs | [VictoriaLogs](docker-compose/victorialogs/monitoring/README.md) ingestion, drops, concurrent queries and disk | Query a known marker and timestamp. Check that dropped counters stop increasing. |
| Growing consumer lag | [AutoMQ alerts](docker-compose/automq/monitoring/alert-rules.yml) and [broker dashboard](docker-compose/automq/monitoring/README.md) | Verify the backlog falls after delivery resumes. Check the original time range for gaps and duplicates. |
| Healthy scrape target but stale charts | [Remote write rules](docker-compose/nightingale/monitoring/alert-rules.yml) for HTTP 413, stalled queues, drops and missing metrics | Compare sample freshness and bytes sent per destination. An active queue can hide a stalled one. |

The example `VMAgentRemoteWriteBacklog` rule fires when a queue stays above 64 MiB for 10 minutes. Calibrate the threshold to your traffic. Use [synthetic tests](docker-compose/nightingale/monitoring/alert-rules.test.yml) to check firing, persistence and recovery. Verify notification delivery separately. Keep an independent observation path for writers. [Monitoring setup](docker-compose/nightingale/monitoring/README.md) · [HTTP 413 troubleshooting](docs/operations/monitoring.md)

| VictoriaLogs · ingestion and capacity | AutoMQ · messages and backlog |
| --- | --- |
| [![VictoriaLogs overview](docs/images/victorialogs-dashboard-overview.png)](docs/images/victorialogs-dashboard-overview.png) | [![AutoMQ overview](docs/images/automq-dashboard-overview.png)](docs/images/automq-dashboard-overview.png) |

## Performance evidence

**Scan fewer blocks and return less data.** On 2026-11-30, a single node held about 10.975 billion log entries, with 3 CPUs, 12 GiB and a query concurrency limit of four. The changes combined VictoriaLogs `v1.55.0`, datasource plugin `0.35.0`, stream filters and optimized sorting for detail queries.

[![Historical timings in milliseconds. The 24-hour list fell from 123 to 32, 24-hour service count from 213 to 19, seven-day service error search from 9873 to 381 and seven-day service count from 4034 to 80.](docs/images/vvg-query-time.svg)](docs/grafana-victorialogs-query-performance-runbook.md)

Each row uses its own baseline in gray, with the tuned time in green. See the [measurements and count checks for matching time windows](docs/grafana-victorialogs-query-performance-runbook.md).

| Change | Observed result |
| --- | --- |
| Filter streams by stable service dimensions. Keep trace IDs and dynamic URLs in detail records. | The seven-day single-service `error` search fell from **9.873 s to 0.381 s**. Blocks scanned fell from 476,066 to 696 and reads from 1,746.78 MB to 8.36 MB. |
| Limit detail rows and trim redundant Kubernetes node labels and annotations. | The same 50-row sample fell from 196,226 to 110,100 bytes, a **43.9%** reduction. |
| Batch Vector events, wait for asynchronous ClickHouse inserts to flush and reduce system log writes. | In a [separate 25-minute observation](docs/performance-tuning-balanced-load-runbook.md) on a shared 4-core, 16 GiB host, NewPart events per 10 minutes fell from 2,730 to 467 and MergeParts from 1,233 to 166. |

> These historical samples reflect several changes together. A cold query spanning a week still took 16.901 s in one observation. For your own measurements, fix the window, filters and row limit. Compare counts first. Record cold and warm latency, scan volume and P95 under concurrency separately. See [query performance](docs/grafana-victorialogs-query-performance-runbook.md) and [resource tuning](docs/performance-tuning-balanced-load-runbook.md).

## Components and contributing

See the [component inventory](docs/operations/lessons.md) and pinned deployment files for current versions. Grafana loads pre-verified plugins from a read-only mount.

- **Core** · [Vector](https://vector.dev/docs/introduction/) · [VictoriaLogs](https://docs.victoriametrics.com/victorialogs/) · [Grafana](https://grafana.com/docs/grafana/latest/)
- **Buffering and analytics** · [AutoMQ](https://docs.automq.com/automq/what-is-automq/overview) · [ClickHouse](https://clickhouse.com/docs/)
- **Metrics and alerts** · [VictoriaMetrics](https://docs.victoriametrics.com/victoriametrics/) · [Nightingale](https://github.com/ccfos/nightingale)

Share reproductions with synthetic data, verification steps and a rollback plan. [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE) · [DB-IP attribution and license](k8s-deployment/vector/gateway/geoip/NOTICE.md)
