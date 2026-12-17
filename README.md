![VVG 日志链路，Vector 采集、VictoriaLogs 检索、Grafana 排障](docs/images/vvg-pipeline.svg)

# VVG 日志采集、查询分析与监控告警

[![配置与回放验证](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml) [![最新版本](https://img.shields.io/github/v/release/seaworld008/vvg-logs-system)](https://github.com/seaworld008/vvg-logs-system/releases/latest) [![MIT](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE) · **简体中文** / [English](README.en.md)

**从一条日志追到一次慢请求，再确认告警为何触发、何时恢复。** VVG 提供主机与 Kubernetes 采集配置、Docker Compose、Grafana 大屏、夜莺告警模板和合成数据回放脚本。

[快速开始](#快速开始) · [架构与选型](#vvg-核心架构) · [查日志](#从报错找到请求) · [访问分析](#访问分析) · [监控告警](#监控与告警) · [性能实测](#性能优化与实测) · [文档地图](docs/README.md)

## 项目背景

用户反馈「刚才结算很慢」，Grafana 却没有新报错。先核对[结算服务有没有漏采](docs/service-coverage.md)，再看[哪个入口的延迟升高](docs/access-analytics.md)，最后确认图上的尖峰来自实时流量还是[历史积压补写](docs/operations/monitoring.md)。

![Grafana 日志检索工作台，可按集群、服务、Pod 和级别筛选，观察命中趋势与错误数](docs/images/vvg-dashboard-overview.png)

图中按级别展示日志命中趋势。可以从这里[追查一条请求](#从报错找到请求)，也可以直接看[缩短历史查询耗时的实测对照](#性能优化与实测)。

## 快速开始

在装有 Git、Docker Engine 和 Python 3 的 Linux 或 WSL2 环境运行。首次验证只用两个镜像，无需真实日志、Grafana 或云账号。

```bash
git clone https://github.com/seaworld008/vvg-logs-system.git
cd vvg-logs-system
docker pull timberio/vector:0.64.0-alpine
docker pull victoriametrics/victoria-logs:v1.56.0
python3 scripts/smoke-direct.py
```

看到以下输出，说明 Vector 发出的随机标记能通过 LogsQL 查到，恰好一条且正文一致。

```text
PASS: Vector -> VictoriaLogs -> LogsQL (one matching event)
```

[验证脚本](scripts/smoke-direct.py)使用临时网络和本机随机端口，完成后清理容器与网络。接下来按[单机部署指南](docs/getting-started.md)接入真实文件和 Grafana，再验证[文件轮转](docs/host-log-rotation-recovery.md)后能否查到下一条新日志。

## VVG 核心架构

**起步用直写。** 为每份文件指定一个读取者，Vector 负责多行合并和字段规范化，VictoriaLogs 保存正文，Grafana 通过 LogsQL 查询。需要跨维护窗口重放时，再将对应来源切到缓冲路径。

```mermaid
flowchart TB
    H["主机文件 · Kubernetes CRI"] --> V["Vector · 合并与规范化"]
    V -->|直写| VL[(VictoriaLogs)]
    V --> AUTOMQ[可选 AutoMQ 集群]
    AUTOMQ --- OBS[(对象存储)]
    AUTOMQ --> C[Vector consumer] --> VL
    VL -->|LogsQL 结果| G["Grafana · 日志检索"]
    VL -->|固定租户| A["vmauth · 只读 MCP"]
    classDef source fill:#d5f8ef,stroke:#168675,color:#07382e
    classDef storage fill:#dcecff,stroke:#3276bc,color:#123453
    classDef view fill:#ffedd3,stroke:#cc8127,color:#552e06
    class H,V,C source
    class AUTOMQ,OBS,VL storage
    class G,A view
```

同一来源的直写与缓冲清单**二选一**。切换时保留 source ID、fingerprint 和 checkpoint。缓冲区写满后会反压，源文件仍可能轮转，重试也可能造成重复。[迁移与对账](docs/vector-064-upgrade.md)

## 为什么选择这套架构

| 现场约束 | 推荐方案 | 代价与验收 |
| --- | --- | --- |
| 主机文件、Java 堆栈、PHP 或 NGINX | [Vector 主机直写](docker-compose/vector/README.md) | 保留独立磁盘队列。验证多行边界、事件时间和轮转后续读 |
| Pod 经常变化，节点会替换 | [DaemonSet 与四条采集路线](docs/log-pipeline-selection.md) | 每节点持久化位点。区分 CRI 分片与应用异常栈，避免重复读取 |
| 后端维护超过本地缓冲，或多个消费组要重放 | [AutoMQ 与对象存储](docs/automq-log-buffer-runbook.md) | 按项目隔离 Topic、消费组和状态。验证断点续传与去重，单节点示例不具备集群高可用 |
| 需要按入口、域名和业务码算延迟分布 | [ClickHouse 分析分支](docs/access-analytics.md) | 只保留批准的结构化字段，用原始时间窗对照汇总与明细 |
| 单机容量不足，或整区中断仍要查完整历史 | [VictoriaLogs 分片与双副本](docs/cluster-ha.md) | 分片解决容量，跨区可用性需要独立完整副本、写入复制与读切换 |

先用[容量预算](docs/capacity-planning.md)估算峰值写入、可容忍中断、留存和并发查询。单机容量足够但对可用性要求高，也可以采用两套独立单机。用[双集群实验](docker-compose/victorialogs/cluster-lab/README.md)验证切换和追平，同机实验无法证明真实跨区容灾能力。

## 从报错找到请求

1. **缩小范围。** 在[日志检索大屏](docs/grafana-victorialogs-log-search-dashboard-guide.md)选项目、命名空间和服务，从最近 15 分钟开始。趋势按日志级别分组，明细默认最多展示 500 行，总量用统计查询确认。
2. **找共同特征。** 用原生 Filters 筛字段，用正文条件组合包含、排除和 AND/OR。编辑条件时不发起查询，点击「应用过滤」后再对照趋势、统计和明细。
3. **回查同一请求。** 如果日志带有可识别的 SkyWalking TID，可跳转 Explore 查其他服务的上下文。保留原时间范围，放宽服务筛选，避免漏掉下游报错。

下面以 `demo` 命名空间、`checkout` 服务为例。先在 Explore 选择最近 15 分钟。请换成现场已有的流标签和值，最小验证脚本仅设置了 `job`。

```logsql
{namespace="demo",container="checkout"} _msg:"timeout"
```

保留同样的条件，按级别计数，确认有多少条匹配日志。

```logsql
{namespace="demo",container="checkout"} _msg:"timeout" | stats by (level) count() as hits
```

<details>
<summary>展开查看正文条件编辑器与原生字段筛选</summary>

![组合包含与排除条件，确认后应用](docs/images/vvg-message-filter-builder.png)

![Grafana 原生 Filters 字段栏](docs/images/vvg-native-filters-bar.png)

对异常类名可先试精确词。中文片段或词中匹配可用子串，注意扫描成本。[研发查询与过滤手册](docs/grafana-victorialogs-研发现场日志查询%20&%20过滤手册.md)

</details>

## VVG 主系统文档

<details>
<summary>按任务查找接入、排障、升级和只读 MCP 手册</summary>

| 任务 | 入口 |
| --- | --- |
| 接入新服务 | [主机格式](docs/host-log-format-rules.md) · [PHP 预检](docs/php-runtime-preflight.md) · [项目清单](docker-compose/vector/host-automq/README.md) · [Kubernetes](k8s-deployment/README.md) |
| 查缺失与延迟 | [服务目录](docker-compose/grafana/service-catalog/README.md) · [轮转漏读](docs/host-log-rotation-recovery.md) · [写入延迟](docs/vector-victorialogs-latency-runbook.md) · [故障索引](docs/troubleshooting.md) |
| 升级与恢复 | [版本巡检与回退](docs/operations/upgrade.md) · [组件与故障记录](docs/operations/lessons.md) · [手动检查版本](https://github.com/seaworld008/vvg-logs-system/actions/workflows/review-versions.yml) |
| AI 辅助排障 | [只读 MCP](docker-compose/mcp-victorialogs/README.md) · [Agent 任务入口](AGENTS.md) · [运维规范](docs/ai-agent-operations-guide.md) |

</details>

<details>
<summary>使用 Agent 按任务查看手册和验收条件</summary>

在仓库根目录使用 Python 3.10+ 和独立虚拟环境。把 `performance` 换成 `list` 列出的任务即可切换主题。版本检查由操作者手动发起。

```bash
python3 -m pip install -r scripts/requirements-automq.txt
python3 scripts/ops.py list
python3 scripts/ops.py plan performance
python3 scripts/ops.py check
```

</details>

<a name="访问分析"></a>

## 附加方案：Gateway 结构化日志分析

**同一份访问日志只读一次。** 排障侧保留查错需要的上下文，分析侧从白名单字段计算流量、错误分布和延迟。采用[访问分流契约](docs/access-analytics.md)后，Gateway 原始 header/body 不会进入 AutoMQ 或对象存储。凭据遮蔽依赖输入格式，上线前需核对实际序列化结果、未知格式和失败分支，并限制原文访问。

```mermaid
flowchart TB
    V["Vector · Gateway / NGINX"]
    V -->|原文遮蔽凭据| VL[(VictoriaLogs)]
    V -->|白名单字段| MQ[独立 AutoMQ Topic]
    MQ --> CONSUMER[Vector consumer] --> CH[(ClickHouse)]
    V -->|白名单直写| CH
    CH -->|明细与汇总| G[Grafana]
    VL -->|Trace 关联日志| G
    classDef source fill:#d5f8ef,stroke:#168675,color:#07382e
    classDef storage fill:#dcecff,stroke:#3276bc,color:#123453
    classDef view fill:#ffedd3,stroke:#cc8127,color:#552e06
    class V,CONSUMER source
    class MQ,CH,VL storage
    class G view
```

![Gateway 合成流量大屏，展示请求总量、成功率、慢请求、延迟分位和接口排行](docs/images/access-overview.png)

**如何读图**　先看 P99 抬升时调用量是否同时变化，再按网关或站点找慢接口，最后回到请求明细。上图由隔离 Grafana 实例用合成流量生成。接口调用次数不能直接推导成功订单数。

- **统计口径**　慢请求严格大于 1,000 ms。P95、P99 与独立 IP 数是近似值。增强版每套含 13 个概览面板和 8 组共 65 个明细面板。
- **控制扫描量**　总览在 6 小时内查询明细，更长窗口依次使用 5 分钟、小时、上海时区自然日汇总。不完整的首尾桶回到明细，避免多算边界请求。
- **多项目接入**　[NGINX 分析](docs/nginx-access.md)按项目独立写入，通过清单限定可查询的站点与域名。单行 JSON 使用[示例格式](docker-compose/vector/nginx-access/log-format.conf)。[生成配置与部署预检](docker-compose/vector/access-analytics/README.md)

<details>
<summary>展开查看多项目 NGINX 和原版 Gateway 大屏</summary>

![多项目 NGINX 合成流量，可按站点、域名和项目筛选](docs/images/nginx-access-overview.png)

[原版 Gateway 65 面板](docker-compose/grafana/routes/gateway-clickhouse/README.md)可独立部署。[ClickHouse 运维手册](docs/vector-clickhouse-gateway-runbook.md)

![原版 Gateway 专题分析](docs/images/clickhouse-gateway-overview.png)

</details>

## 监控与告警

日志负责解释请求发生了什么，指标负责发现采集、存储或监控链路本身的故障。使用这套监控方案时，先配置[夜莺与 VictoriaMetrics](docker-compose/nightingale/README.md)，再按部署范围导入大屏、规则，选择业务组和数据源。父级 Compose 不会自动安装告警。

```mermaid
flowchart TB
    S["Vector · VictoriaLogs"] --> W["vmagent 或 Prometheus Agent"]
    B["AutoMQ · 按需采集"] --> W
    W -->|远程写入| VM[(VictoriaMetrics)]
    VM --> D["夜莺 · 指标看板"]
    VM --> N["夜莺 · 告警触发与恢复"]
    classDef source fill:#d5f8ef,stroke:#168675,color:#07382e
    classDef storage fill:#dcecff,stroke:#3276bc,color:#123453
    classDef view fill:#ffedd3,stroke:#cc8127,color:#552e06
    class S,B,W source
    class VM storage
    class D,N view
```

| 看到的信号 | 下一步检查 | 验收依据 |
| --- | --- | --- |
| 日志突然减少 | [VictoriaLogs 监控](docker-compose/victorialogs/monitoring/README.md)中的写入、拒写、查询并发和磁盘 | 用已知标记核对最新正文与时间，确认丢弃计数没有继续增长 |
| 消费延迟持续上升 | [AutoMQ 规则](docker-compose/automq/monitoring/alert-rules.yml)与[大屏](docker-compose/automq/monitoring/README.md)的 Broker、发送错误和消费进度 | 恢复发送后确认积压持续下降，核对原时间窗是否有遗漏或重放 |
| 采集目标在线，图上却没有新数据 | [远写规则](docker-compose/nightingale/monitoring/alert-rules.yml)中的 HTTP 413、队列停滞、丢弃和指标缺失 | 按目的端检查最新样本时间和发送增量，避免其他队列掩盖故障 |

**例子**　模板中的 `VMAgentRemoteWriteBacklog` 在单队列待发数据超过 64 MiB 且持续 10 分钟时告警。按实际流量校准阈值。用[合成样本](docker-compose/nightingale/monitoring/alert-rules.test.yml)验证触发、保持和恢复，通知送达另行验收。为写入器保留独立观测路径，防止远写中断时告警也失去数据。[远写大屏与规则验证](docker-compose/nightingale/monitoring/README.md) · [413 故障处理](docs/operations/monitoring.md)

| VictoriaLogs · 写入与容量 | AutoMQ · 消息与积压 |
| --- | --- |
| [![VictoriaLogs 监控概览](docs/images/victorialogs-dashboard-overview.png)](docs/images/victorialogs-dashboard-overview.png) | [![AutoMQ 监控概览](docs/images/automq-dashboard-overview.png)](docs/images/automq-dashboard-overview.png) |

## 性能优化与实测

**先减少扫描，再控制返回量。** 2026-11-30 的单节点记录中，VictoriaLogs 约有 109.75 亿条存量日志，容器上限 3 CPU、12 GiB，查询并发上限 4。该轮升级到 VictoriaLogs `v1.55.0` 与 Grafana 数据源插件 `0.35.0`，将普通字段筛选改为流索引过滤，并优化明细排序。

[![历史查询耗时，24 小时列表 123 到 32 毫秒，24 小时单服务统计 213 到 19 毫秒，7 天单服务 error 查询 9873 到 381 毫秒，7 天单服务统计 4034 到 80 毫秒](docs/images/vvg-query-time.svg)](docs/grafana-victorialogs-query-performance-runbook.md)

每行以该查询的旧耗时为基准，灰色为优化前，绿色为优化后。点击图表查看[原始记录和同窗计数校验](docs/grafana-victorialogs-query-performance-runbook.md)。

| 做了什么 | 现场观察到的效果 |
| --- | --- |
| 把稳定的服务维度放进流过滤，Trace ID 和动态 URL 留在明细 | 7 天单服务 `error` 查询从 **9.873 秒降到 0.381 秒**。扫描块从 476,066 减至 696，读取量从 1,746.78 MB 减至 8.36 MB |
| 限制明细行数，返回前剔除冗余 Kubernetes 节点标签和注解 | 同一组 50 行样例的响应从 196,226 字节降至 110,100 字节，减少 **43.9%** |
| Vector 合批、ClickHouse 异步写入并等待落盘，降低系统日志刷盘频率 | 另一台 4 核、16 GiB 共享主机的 [25 分钟观察](docs/performance-tuning-balanced-load-runbook.md)中，10 分钟窗口的 NewPart 从 2,730 减至 467，MergeParts 从 1,233 减至 166 |

> 这些是历史环境的组合优化结果。跨周首次冷读仍出现过 16.901 秒的样本。当前版本、不同机器和不同查询的数据分布都可能改变结果。复测时固定时间范围、筛选条件和返回行数，先比匹配总数，再分开记录冷读、热读、扫描量与并发下的 P95。[查询性能手册](docs/grafana-victorialogs-query-performance-runbook.md) · [资源调优手册](docs/performance-tuning-balanced-load-runbook.md)

## 官方组件能力

| 组件 | 仓库中的用途 |
| --- | --- |
| [Vector](https://vector.dev/docs/introduction/) · [VictoriaLogs](https://docs.victoriametrics.com/victorialogs/) · [Grafana](https://grafana.com/docs/grafana/latest/) | 采集、存储、LogsQL 检索和大屏。Grafana 插件预先校验并只读挂载 |
| [AutoMQ](https://docs.automq.com/automq/what-is-automq/overview) · [ClickHouse](https://clickhouse.com/docs/) | 可选的集中缓冲、消费组重放与结构化分析 |
| [VictoriaMetrics](https://docs.victoriametrics.com/victoriametrics/) · [Nightingale 夜莺](https://github.com/ccfos/nightingale) | 指标存储、看板、告警与恢复验证 |

版本以[仓库组件清单](docs/operations/lessons.md)和各目录固定配置为准。官方公开 benchmark 仅供对照测试条件。部署前请用自己的日志和查询负载验证容量。

## 贡献与许可

欢迎提交可复现的故障样本、接入格式和调优对照。请使用合成数据，附上验证步骤与回退方式。[贡献指南](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [MIT 许可](LICENSE) · [DB-IP 数据归属与许可](k8s-deployment/vector/gateway/geoip/NOTICE.md)
