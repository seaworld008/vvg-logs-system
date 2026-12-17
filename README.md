# VVG 日志系统

**Vector 采集，VictoriaLogs 检索，Grafana 排障。** 从一条可以查到正文的日志开始，按需增加队列、访问分析或双集群容灾。

[![CI](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml) [![Release](https://img.shields.io/github/v/release/seaworld008/vvg-logs-system)](https://github.com/seaworld008/vvg-logs-system/releases/latest) [![License](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE)

[快速开始](#快速开始) · [Vector 升级](docs/vector-064-upgrade.md) · [部署选型](#日志链路选型) · [集群高可用](docs/cluster-ha.md) · [访问分析](docs/access-analytics.md) · [文档地图](docs/README.md) · [English](README.en.md)

![VVG 日志检索工作台，含级别趋势、组合过滤和日志明细](docs/images/vvg-dashboard-overview.png)

## Agent 运维入口

先读 [AGENTS.md](AGENTS.md)。从仓库根目录执行，使用 Python 3.10+。将 `upgrade` 换成 `list` 输出的相应任务名即可查看手册、检查命令与验收条件。

```bash
python3 -m pip install -r scripts/requirements-automq.txt
python3 scripts/ops.py list
python3 scripts/ops.py plan upgrade
python3 scripts/ops.py check
```

| 任务 | 从这里开始 |
|---|---|
| 人工发起版本巡检 | [升级手册](docs/operations/upgrade.md) · [手动运行](https://github.com/seaworld008/vvg-logs-system/actions/workflows/review-versions.yml) |
| 夜莺部署和采集 | [独立部署](docker-compose/nightingale/README.md) · [Categraf、集群采集与远写](docs/operations/monitoring.md) |
| 监控、告警与大屏 | [夜莺告警与远写大屏](docker-compose/nightingale/monitoring/README.md) · [日志检索](docs/grafana-victorialogs-log-search-dashboard-guide.md) |
| 定位故障与复盘 | [按症状检索](docs/operations/lessons.md) · [经验源文件](ops/lessons.yaml) |

## 快速开始

在 Linux 或 WSL2 的 Docker 环境，用 Python 3 跑通一次写入和检索。无需准备集群、账号、真实日志或 Grafana 插件。

```bash
git clone https://github.com/seaworld008/vvg-logs-system.git
cd vvg-logs-system
docker pull timberio/vector:0.64.0-alpine
docker pull victoriametrics/victoria-logs:v1.56.0
python3 scripts/smoke-direct.py
```

脚本创建临时网络，Vector 从标准输入发送一个随机标记，VictoriaLogs 只绑定本机随机端口。LogsQL 查回**恰好一条且正文相同**时输出 `PASS`，随后清理临时资源。它验证最短写查路径。接入自己的文件、部署 Grafana 和做轮转验收请继续看[部署指南](docs/getting-started.md)。

## 日志链路选型

| 你现在的问题 | 优先选择 | 验收目标 |
|---|---|---|
| 几台主机，需要查 Java 堆栈或 NGINX | [主机直写](docker-compose/vector/README.md) | 正文、时间、服务名准确，轮转后仍有新日志 |
| Kubernetes 节点和 Pod 不断变化 | [DaemonSet 直写](docs/log-pipeline-selection.md) | 每节点有独立位点，CRI 分片与应用栈边界正确 |
| 后端维护时间超过本地缓冲，或需要多组重放 | [AutoMQ + 对象存储](docs/automq-log-buffer-runbook.md) | 能排空峰值积压，按组恢复 offset，识别重放重复 |
| 主机、共享文件和多项目并存 | [主机项目清单](docker-compose/vector/host-automq/README.md) | 一份文件只有一个读取者，按项目隔离身份 |
| 需要看业务码、慢请求、P99，再回查 Trace | [Gateway / NGINX 分流](docs/access-analytics.md) | 每个时间范围的调用量和慢请求数与明细一致 |
| 单机容量不足，或者维护期间也要完整查询 | [分片与双集群](docs/cluster-ha.md) | 确认单节点及整侧失效时的读写边界，演练恢复 |

规模用[持续写入率、最大容忍中断、留存和查询负载](docs/capacity-planning.md)衡量。队列、分析和高可用可以分别选择。小系统若有跨区可用性要求，也可以先做两套单机复制。

## 项目背景

日志系统最容易被忽略的故障，是进程都在运行，但某个服务已经漏采、正文为空，或者图上的高峰只是历史积压在补写。本仓库把文件发现、多行日志、队列恢复、检索、统计和告警连成可以逐步核对的流程。部署资产按服务存放，生成器、回放测试和故障手册随同版本发布。

## VVG 核心架构

```mermaid
flowchart LR
    H[主机文件 / Kubernetes CRI] --> V[Vector · 单一读取者]
    V -->|默认直写| VL[(VictoriaLogs)]
    V -->|可选缓冲| AUTOMQ[可选 AutoMQ 集群]
    AUTOMQ --- OBS[(对象存储)]
    AUTOMQ --> C[Vector consumer]
    C --> VL
    G[Grafana / LogsQL] -->|查询| VL
    AI[只读 MCP] --> AUTH[vmauth · 固定租户] --> VL
```

图中两条写入路径按来源二选一。Gateway 排障原文与分析事件的分流见下方独立架构图。日志查询与指标告警各自独立，适合在后端故障时从外部判断是否停止写入。

## 为什么选择这套架构

- **先保住采集边界。** 保留 source ID、fingerprint、checkpoint 和独立磁盘队列。主机共享文件只有一个所有者。日志头决定多行边界，普通异常堆栈不按固定行数拆开。
- **只在需要时引入缓冲。** 本地 `disk + block` 可覆盖短暂波动。需要集中重放再启用 AutoMQ。缓冲有容量上限，源文件可能轮转，重试可能产生重复。单节点 Broker 示例不提供集群高可用。
- **把查正文和做统计分开。** VictoriaLogs 支持全文、字段和上下文检索。ClickHouse 承担结构化分析。用户 ID、Trace ID 和动态 URL 不进入高基数流标签。
- **按故障目标扩容。** 单个 VictoriaLogs 集群把数据分到多个存储节点。需要单区故障后仍可完整查询时，将全量日志复制到另一个独立故障域。[在本机演练切换](docker-compose/victorialogs/cluster-lab/README.md)。

## VVG 主系统文档

| 角色 | 从这里开始 |
|---|---|
| 研发排障 | [检索与过滤速查](docs/grafana-victorialogs-研发现场日志查询%20&%20过滤手册.md) · [大屏导入](docs/grafana-victorialogs-log-search-dashboard-guide.md) |
| 应用接入 | [四条 Kubernetes 路线](docs/log-pipeline-selection.md) · [主机格式](docs/host-log-format-rules.md) · [PHP 预检](docs/php-runtime-preflight.md) |
| 平台值守 | [服务缺失](docs/service-coverage.md) · [轮转漏读](docs/host-log-rotation-recovery.md) · [写入延迟](docs/vector-victorialogs-latency-runbook.md) · [查询性能](docs/grafana-victorialogs-query-performance-runbook.md) |
| 平台维护 | [资源调优](docs/performance-tuning-balanced-load-runbook.md) · [集群迁移](docs/cluster-ha.md) · [故障索引](docs/troubleshooting.md) |
| AI 与自动化 | [只读 MCP](docker-compose/mcp-victorialogs/README.md) · [变更和验收规范](docs/ai-agent-operations-guide.md) |

<details><summary>查看多条件检索界面</summary>

组合条件支持包含、排除和 AND/OR。编辑时不查询，应用后同步明细、统计和按级别分组的趋势。原生 Filters 负责结构化字段。

![多条件过滤与应用按钮](docs/images/vvg-message-filter-builder.png)

</details>

## 附加方案：Gateway 结构化日志分析

![使用合成数据在独立 Grafana 实例渲染的访问概览](docs/images/access-overview.png)

一次读取，分两路。按[接入契约](docs/access-analytics.md)启用后，Gateway 原始 header/body 不会进入 AutoMQ 或对象存储。排障分支先遮蔽已识别的认证凭据，再直写 VictoriaLogs。分析分支只发送白名单字段。上线前须验证日志格式、敏感字段和失败路径。

```mermaid
flowchart LR
    SRC[Gateway / NGINX] --> V[Vector]
    V --> MASK[排障原文 · 凭据遮蔽] --> VL[(VictoriaLogs)]
    V --> PARSE[访问字段白名单]
    PARSE -->|直写| CH[(ClickHouse)]
    PARSE -->|缓冲| MQ[独立 Topic]
    MQ --> CONSUMER[Vector consumer] --> CH
    CH --> AGG[5 分钟 / 小时 / 自然日]
    AGG --> BOARD[Grafana 多网关分析]
    BOARD -.->|Trace 回查| VL
```

- [原有 65 面板大屏](docker-compose/grafana/routes/gateway-clickhouse/README.md)可单独部署。Gateway 与 NGINX 的增强版共用 13 个首页面板、8 组 65 个明细面板，支持单选、多选和 All。选定时间段内未满的首尾桶从明细补齐。
- 慢请求严格大于 **1000 ms**。P99 和异常尖峰保留折线，趋势曲线只改变点间连接。按路径统计的接口调用不等于成功订单或活跃用户。
- [主机网关](docker-compose/vector/access-analytics/README.md) · [NGINX JSON 格式](docker-compose/vector/nginx-access/log-format.conf) · [ClickHouse 运维](docs/vector-clickhouse-gateway-runbook.md)

### 多项目 NGINX 访问分析

使用[项目、站点和域名清单](docker-compose/vector/nginx-access/catalog.example.yaml)生成一张筛选大屏。各项目沿用独立明细和三级汇总，4 个普通视图只读取清单允许的入口。已有单项目用户可继续用 `nginx` 渲染。业务码、租户和设备信息缺失时保留空位。参阅[接入、核对与回退](docs/nginx-access.md)。

主机访问分析会同时生成启动 YAML、环境示例和指标配置。可对同机多个目录一次执行[部署预检](docker-compose/vector/access-analytics/README.md#部署与维护)，核对容器名、端口、挂载和消费组。

![使用合成流量在隔离 Grafana 中渲染的多项目 NGINX 首页](docs/images/nginx-access-overview.png)

<details><summary>更多大屏与监控预览</summary>

![Gateway 专题分析](docs/images/clickhouse-gateway-overview.png)

[AutoMQ 监控及告警](docker-compose/automq/monitoring/README.md)

![AutoMQ 监控](docs/images/automq-dashboard-overview.png)

[VictoriaLogs 监控及告警](docker-compose/victorialogs/monitoring/README.md)

![VictoriaLogs 监控](docs/images/victorialogs-dashboard-overview.png)

</details>

## 官方组件能力

| 用途 | 官方资料 | 本仓库使用范围 |
|---|---|---|
| 采集 | [Vector](https://vector.dev/docs/introduction/) | `0.64.0`，文件、CRI、多行、路由和缓冲 |
| 检索 | [VictoriaLogs](https://docs.victoriametrics.com/victorialogs/) | 单机 `v1.56.0`，双集群实验 `v1.56.0` |
| 展示 | [Grafana](https://grafana.com/docs/grafana/latest/) | `13.4.0-ubuntu`，外置只读插件，正式启动不联网安装 |
| 消息缓冲 | [AutoMQ](https://docs.automq.com/automq/what-is-automq/overview) | Kafka 协议、项目隔离、消费组重放 |
| 访问分析 | [ClickHouse](https://clickhouse.com/docs/) | `26.11.22.26-alpine`，按时间分区的明细与增量汇总 |
| 运行监控 | [VictoriaMetrics](https://docs.victoriametrics.com/victoriametrics/) · [Nightingale](https://github.com/ccfos/nightingale) | 采集、指标、告警和恢复验证 |

官方公开 benchmark 只用于比较测试条件。本仓库不承诺固定吞吐、压缩率和成本节省比例。版本以各目录固定配置为准，升级前阅读[兼容性与验证边界](docs/README.md)。

## 贡献与许可证

欢迎补充可复现的故障样本、接入格式和部署验证。请按[贡献指南](CONTRIBUTING.md)提交合成数据和验收步骤，安全问题见[安全说明](SECURITY.md)。代码采用 [MIT](LICENSE)。GeoIP 数据另遵循 [DB-IP 归属与许可](k8s-deployment/vector/gateway/geoip/NOTICE.md)。
