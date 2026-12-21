![VVG pipeline from Vector collection through VictoriaLogs search to Grafana investigation](docs/images/vvg-pipeline.svg)

# VVG · Log collection, search, analytics and alerting

[![Validation and replay](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml) [![Release](https://img.shields.io/github/v/release/seaworld008/vvg-logs-system)](https://github.com/seaworld008/vvg-logs-system/releases/latest) [![MIT](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE) · [简体中文](README.md) / **English**

**Search logs, analyze Gateway and NGINX traffic, and verify alert recovery.** VVG combines Vector, VictoriaLogs and Grafana with deployment files, dashboards and tested examples for hosts and Kubernetes.

**[Try the interactive demo](https://seaworld008.github.io/vvg-logs-system/?lang=en)** · [Quick start](#quick-start) · [Guides](#operations-guides) · [Architecture](#architecture) · [Search](#find-the-request) · [Analytics](#gateway-and-nginx-analytics) · [Alerts](#monitoring-and-alerts) · [Performance](#performance-evidence) · [Components](#components)

## Why VVG

**Without centralized logging, troubleshooting often starts with finding the right machine.** A request can cross a gateway and several services, leaving fragments on different hosts and containers. Engineers have to identify the instances, line up timestamps and follow a request ID across files. By the time they reproduce the fault, a container may have been replaced or the relevant file rotated away.

**Centralizing logs brings a second challenge. How much history can the team keep and search within its infrastructure budget?** In a typical ELK deployment (Elasticsearch, Logstash and Kibana), indexes and replicas take disk space, ingestion and background merges consume CPU, and searches rely on heap memory and the filesystem cache. Longer retention, traffic spikes and concurrent investigations all put pressure on capacity.

**VVG aims to keep more history searchable on a fixed infrastructure budget.** In the [verified stack](docs/operations/lessons.md), **Vector 0.64.0** reconstructs stack traces and extracts fields at the source. **VictoriaLogs 1.56.0** groups logs by stream and compresses each column. **Grafana 13.4.0** lets engineers follow a spike to the underlying messages. ClickHouse aggregates Gateway and NGINX traffic, while VictoriaMetrics and Nightingale track collection backlogs and alert recovery.

### How much capacity does the same log volume need?

The [VictoriaMetrics benchmark](https://github.com/VictoriaMetrics/logs-benchmark/tree/main/results/2026-10-ingest) sent the same structured logs to Elasticsearch 9.5.5 (ES) and VictoriaLogs 1.53.0 (VL). Each ran on its own node with 8 vCPUs and 32 GB of RAM. The figures are medians of three runs.

| Resource | ES | VL | VL / ES |
| --- | ---: | ---: | ---: |
| Disk per million log lines | 266 MiB | 56 MiB | About 1/5 |
| Average CPU | 5.2 cores | 1.6 cores | About 1/3 |
| Peak memory | 16.8 GiB | 0.8 GiB | About 1/21 |

CPU and memory were measured at 40,000 lines per second. Peak memory excludes the OS page cache and reflects the fixed heap reserved by Elasticsearch. These figures cover storage engines only. [Size the whole deployment](docs/capacity-planning.md) for your log formats, replica count and retention period.

**Our own query measurements** compare VVG before and after tuning. On a single node holding about 10.975 billion entries, we searched seven days of logs for `error` in one service. After upgrading components and improving stream filtering and sorting, that query took **0.381 s instead of 9.873 s**, about **1/26 of its original duration**. [Test conditions and results](docs/grafana-victorialogs-query-performance-runbook.md)

![Grafana log search with project, service, Pod and severity filters, a hits chart and error counts](docs/images/vvg-dashboard-overview.png)

**First time here?** [Select the error spike in the demo](https://seaworld008.github.io/vvg-logs-system/?lang=en) to explore synthetic messages in your browser. **Operating a deployment?** Go to the [routing decisions](#architecture) or [historical measurements](#performance-evidence).

## Quick start

Use Git, Docker Engine and Python 3 on Linux or WSL2. This test needs two images and synthetic input. It runs without Grafana or a cloud account.

```bash
git clone https://github.com/seaworld008/vvg-logs-system.git
cd vvg-logs-system
docker pull timberio/vector:0.64.0-alpine
docker pull victoriametrics/victoria-logs:v1.56.0
python3 scripts/smoke-direct.py
```

The [smoke test](scripts/smoke-direct.py) sends a unique marker through Vector. It uses LogsQL, the VictoriaLogs query language, over loopback to check for exactly one matching message with the same body. It removes the temporary containers and network.

```text
PASS: Vector -> VictoriaLogs -> LogsQL (one matching event)
```

Next, [connect a file and Grafana](docs/getting-started.md). Check that a fresh line remains searchable after [file rotation](docs/host-log-rotation-recovery.md).

## Operations guides

Use the [documentation map](docs/README.md) to find deployment files and recovery steps. Most linked runbooks are in Chinese.

| Task | Guides |
| --- | --- |
| Onboard a service | [File formats](docs/host-log-format-rules.md) · [PHP preflight](docs/php-runtime-preflight.md) · [Project inventory](docker-compose/vector/host-automq/README.md) · [Kubernetes](k8s-deployment/README.md) |
| Search application logs | [Dashboard setup](docs/grafana-victorialogs-log-search-dashboard-guide.md) · [LogsQL examples](docs/grafana-victorialogs-研发现场日志查询%20&%20过滤手册.md) |
| Analyze traffic | [Gateway](docs/access-analytics.md) · [NGINX direct delivery](docs/nginx-direct.md) · [Multi-project NGINX](docs/nginx-access.md) · [Deployment preflight](docker-compose/vector/access-analytics/README.md) · [ClickHouse](docs/vector-clickhouse-gateway-runbook.md) |
| Monitor and alert | [Nightingale](docker-compose/nightingale/README.md) · [Metrics and remote write](docs/operations/monitoring.md) · [Rule tests](docker-compose/nightingale/monitoring/README.md) |
| Investigate gaps | [Service catalog](docker-compose/grafana/service-catalog/README.md) · [Missed rotation](docs/host-log-rotation-recovery.md) · [Ingestion latency](docs/vector-victorialogs-latency-runbook.md) · [Troubleshooting](docs/troubleshooting.md) |
| Upgrade and recover | [Upgrade and rollback](docs/operations/upgrade.md) · [Components and incidents](docs/operations/lessons.md) · [Manual version review](https://github.com/seaworld008/vvg-logs-system/actions/workflows/review-versions.yml) |
| Agent-assisted investigations | [Read-only MCP](docker-compose/mcp-victorialogs/README.md) · [Task entry points](AGENTS.md) · [Operations guide](docs/ai-agent-operations-guide.md) |

## Architecture

The same platform answers three questions. **What happened?** Search the message in VictoriaLogs. **Which requests were slow?** Analyze structured events in ClickHouse. **Is the pipeline healthy?** Check time series and alerts in VictoriaMetrics and Nightingale. Each path has its own verification steps.

**For log search, start with direct ingestion.** Assign one reader per file. Vector reconstructs multiline events and normalizes fields. VictoriaLogs stores the message body. Grafana queries it using LogsQL. Introduce a broker only for sources that need independent replay or a longer outage window.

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
3. **Follow the trace.** A trace ID links the messages generated by one request across services. For messages containing a recognized SkyWalking TID, open Explore, keep the time range and relax the service filter to find downstream failures.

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

## Gateway and NGINX analytics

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

### Gateway · Compare latency with business status

![Gateway overview with synthetic volume, success rate, slow requests, percentiles and endpoint rankings](docs/images/access-overview.png)

The synthetic example shows **44,173 calls, 180 ms mean latency and a P99 of 1,503 ms**. P99 estimates the point at or below which 99% of requests complete. A low mean can still hide a slow group. Start with the slow endpoint ranking, compare business status with HTTP status, then follow the trace ID into the logs.

- **928 requests exceeded 1,000 ms** in this sample. Exactly 1,000 ms does not count. A request to the checkout endpoint alone cannot establish a completed order.
- The enhanced Gateway and NGINX dashboards each have 13 overview panels and 65 detail panels in eight groups. P95, P99 and unique IP counts are estimates.

### NGINX · Isolate a site across projects

![NGINX dashboard using synthetic traffic across projects and domains](docs/images/nginx-access-overview.png)

For a new host, use [nginx-direct](docs/nginx-direct.md) to log HTTP and HTTPS to one JSON file per domain while retaining existing access logs. One Vector reader delivers structured events to VictoriaLogs and ClickHouse. NGINX measures HTTP requests. The application Gateway measures calls and business codes. A request may appear at both layers, so never add these counts.

A healthy global success rate can hide an outage on a low-traffic site. Filter the same interval by project, site and domain before comparing status codes and paths. The [multi-project inventory](docs/nginx-access.md) limits reads to approved sites. Each project writes to its own tables. Use the [JSON access log format](docker-compose/vector/nginx-access/log-format.conf) and [deployment preflight](docker-compose/vector/access-analytics/README.md). Keep error logs in the search path.

Overview queries read detail rows for up to six hours. Longer ranges use five-minute, hourly or Shanghai calendar-day rollups. Partial buckets at both ends read detail rows to preserve the selected interval.

<details>
<summary>Original Gateway dashboard and compatibility</summary>

The [original 65-panel dashboard](docker-compose/grafana/routes/gateway-clickhouse/README.md) can run independently. [ClickHouse runbook](docs/vector-clickhouse-gateway-runbook.md)

![Original Gateway analytics](docs/images/clickhouse-gateway-overview.png)

</details>

## Monitoring and alerts

[Kingdee ERP monitoring case](docs/cases/kingdee-erp/README.md) · [Dashboard template](docs/cases/kingdee-erp/grafana.json)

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
| Stale access dashboard | [Analytics rules](docker-compose/vector/access-analytics/alerts.yaml) for parse rejections, backlog and failed inserts | Reconcile received, parsed and written events. Compare rollups to detail rows for the same window. |
| Sudden drop in logs | [VictoriaLogs](docker-compose/victorialogs/monitoring/README.md) ingestion, drops, concurrent queries and disk | Query a known marker and timestamp. Check that dropped counters stop increasing. |
| Growing consumer lag | [AutoMQ alerts](docker-compose/automq/monitoring/alert-rules.yml) and [broker dashboard](docker-compose/automq/monitoring/README.md) | Verify the backlog falls after delivery resumes. Check the original time range for gaps and duplicates. |
| Healthy scrape target but stale charts | [Remote write rules](docker-compose/nightingale/monitoring/alert-rules.yml) for HTTP 413, stalled queues, drops and missing metrics | Compare sample freshness and bytes sent per destination. An active queue can hide a stalled one. |

The example `VMAgentRemoteWriteBacklog` rule fires when a queue stays above 64 MiB for 10 minutes. A queue below the threshold can clear the alert even when older samples are missing. Check the oldest pending timestamp and drop counters before closing the incident. Use [synthetic tests](docker-compose/nightingale/monitoring/alert-rules.test.yml) to check firing, persistence and recovery. Verify notification delivery separately. Keep an independent observation path for writers. [Monitoring setup](docker-compose/nightingale/monitoring/README.md) · [HTTP 413 troubleshooting](docs/operations/monitoring.md)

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

## Components

Choose components by workload. The quick start uses only Vector and VictoriaLogs. Grafana adds interactive dashboards. See the [version inventory](docs/operations/lessons.md) for pinned versions.

| Component | Role | Why it helps |
| --- | --- | --- |
| [Vector](https://vector.dev/docs/introduction/) | Read files and container logs | Reassemble stack traces, transform fields and route events. Checkpoints help the reader resume after a restart. |
| [VictoriaLogs](https://docs.victoriametrics.com/victorialogs/) | Store and search logs | Narrow the search to streams before inspecting messages, context and counts with LogsQL. |
| [Grafana](https://grafana.com/docs/grafana/latest/) | Investigate changes in a dashboard | Carry the time range and filters from a spike into detailed queries in Explore. |
| [ClickHouse](https://clickhouse.com/docs/) | Analyze Gateway and NGINX requests | Combine columnar reads and rollups to compare volume and latency percentiles by endpoint, status and time. |
| [AutoMQ](https://docs.automq.com/automq/what-is-automq/overview) | Buffer and replay events | Kafka-compatible clients and independent consumer groups let each downstream store catch up at its own pace. |
| [Categraf](https://github.com/flashcatcloud/categraf) | Observe hosts | Input plugins collect host and application signals to distinguish resource pressure from ingestion failures. |
| [vmagent](https://docs.victoriametrics.com/victoriametrics/vmagent/) | Scrape and forward metrics | Relabel samples and use persistent queues to absorb brief interruptions. |
| [Prometheus Agent](https://prometheus.io/docs/prometheus/latest/getting_started/) | Forward metrics from Prometheus environments | Reuse existing discovery and scrape rules with remote storage. Choose this or vmagent per environment. |
| [VictoriaMetrics](https://docs.victoriametrics.com/victoriametrics/) | Store time series | Compare write rates, backlog and resource use with PromQL-compatible queries. |
| [Nightingale](https://github.com/ccfos/nightingale) | Evaluate alerts in Nightingale | Organize rules by business group, define notification scope and track firing and recovery. |
| [vmauth](https://docs.victoriametrics.com/victoriametrics/vmauth/) | Control access to queries | Limit query paths and pin the tenant for each MCP environment. |
| [mcp-victorialogs](https://github.com/VictoriaMetrics/mcp-victorialogs) | Connect AI assistants to logs | The repository restricts tools, response sizes and timeouts for read-only investigation. |

Grafana loads verified plugins from a read-only mount. Compare benchmark conditions with your workload before sizing a deployment.

## Operations tasks

From the repository root, use Python 3.10+ in a virtual environment. Replace `performance` with a task from `list`. Version review runs only when requested.

```bash
python3 -m pip install -r scripts/requirements-automq.txt
python3 scripts/ops.py list
python3 scripts/ops.py plan performance
python3 scripts/ops.py check
```

## Contributing and license

Share reproductions with synthetic data, verification steps and a rollback plan. [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE) · [DB-IP attribution and license](k8s-deployment/vector/gateway/geoip/NOTICE.md)
