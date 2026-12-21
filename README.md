![VVG 日志链路，Vector 采集、VictoriaLogs 检索、Grafana 排障](docs/images/vvg-pipeline.svg)

# VVG 日志采集、查询分析与监控告警

[![配置与回放验证](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/seaworld008/vvg-logs-system/actions/workflows/validate.yml) [![最新版本](https://img.shields.io/github/v/release/seaworld008/vvg-logs-system)](https://github.com/seaworld008/vvg-logs-system/releases/latest) [![MIT](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE) · **简体中文** / [English](README.en.md)

**查应用日志、分析 Gateway 与 NGINX 访问流量、追踪告警恢复。** VVG 以 Vector、VictoriaLogs 和 Grafana 为基础，提供主机与 Kubernetes 部署配置、仪表盘和可复现的验证脚本。

**[在线体验 VVG](https://seaworld008.github.io/vvg-logs-system/)** · [快速开始](#快速开始) · [主系统文档](#vvg-主系统文档) · [架构选型](#vvg-核心架构) · [日志检索](#从报错找到请求) · [网关与 NGINX](#gateway-与-nginx-日志分析) · [监控告警](#监控与告警) · [性能实测](#性能优化与实测) · [组件速查](#官方组件能力)

## 项目背景

**没有统一的日志系统，排障往往从找机器开始。** 一次请求经过网关和多个微服务，日志散落在不同主机和容器里。研发人员要逐台查文件、对齐时间戳，再用请求 ID 拼出调用过程。等到收到故障反馈，容器可能已经重建，关键日志也可能已被清理。

**日志集中后，留存和检索又成了成本问题。** 以常见的 ELK（Elasticsearch、Logstash、Kibana）为例，索引和副本占用磁盘，持续写入和后台合并消耗 CPU，检索还需要堆内存和文件系统缓存。业务增长后，高峰期多人同时查日志，响应可能变慢。扩容会推高成本，缩短留存又可能查不到上周的故障。

**VVG 的设计目标是让日志存得更久，查询时扫描得更少。** [当前验证的组合](docs/operations/lessons.md)采用 **Vector 0.64.0** 合并堆栈、提取字段，**VictoriaLogs 1.56.0** 按日志流组织数据并按列压缩。研发人员在 **Grafana 13.4.0** 中按服务和时间缩小范围，再从趋势图回查原文。Gateway 和 NGINX 的访问统计交给 ClickHouse，VictoriaMetrics 与夜莺负责监控采集积压和告警恢复。

### 相同的日志量，需要多少资源？

[VictoriaMetrics 团队的公开基准](https://github.com/VictoriaMetrics/logs-benchmark/tree/main/results/2026-10-ingest)使用相同的结构化日志。Elasticsearch 9.5.5（ES）和 VictoriaLogs 1.53.0（VL）各用一台 8 vCPU、32 GB 内存的机器。下表为三轮测试的中位数。

| 资源用量 | ES | VL | VL / ES |
| --- | ---: | ---: | ---: |
| 每百万条日志占用的磁盘 | 266 MiB | 56 MiB | 约 1/5 |
| 平均 CPU | 5.2 核 | 1.6 核 | 约 1/3 |
| 峰值内存 | 16.8 GiB | 0.8 GiB | 约 1/21 |

CPU 和内存取每秒写入 4 万条时的数据。内存不含操作系统页缓存，且 ES 预留了固定大小的堆。表中只比较存储引擎，整套系统的成本还取决于日志格式、副本数和留存周期。[如何估算自己的容量](docs/capacity-planning.md)

**VVG 调优实例。** 在存有约 109.75 亿条日志的单节点上，我们选取同一服务连续 7 天的日志，检索关键词 `error`。升级组件并优化流过滤和排序后，查询耗时从 **9.873 秒降至 0.381 秒**，约为优化前的 **1/26**。[查看测试条件与完整结果](docs/grafana-victorialogs-query-performance-runbook.md)

![Grafana 日志检索工作台，可按集群、服务、Pod 和级别筛选，观察命中趋势与错误数](docs/images/vvg-dashboard-overview.png)

**第一次接触日志系统？** 在[浏览器演示](https://seaworld008.github.io/vvg-logs-system/)里点一下错误高峰，就能看到对应的合成日志，无需安装。**准备部署或调优？** 直接看[部署选型](#为什么选择这套架构)和[历史性能对照](#性能优化与实测)。

## 快速开始

在装有 Git、Docker Engine 和 Python 3 的 Linux 或 WSL2 环境运行。首次验证只用两个镜像，无需真实日志、Grafana 或云账号。

```bash
git clone https://github.com/seaworld008/vvg-logs-system.git
cd vvg-logs-system
docker pull timberio/vector:0.64.0-alpine
docker pull victoriametrics/victoria-logs:v1.56.0
python3 scripts/smoke-direct.py
```

脚本用 Vector 写入一个随机标记，再用 VictoriaLogs 的查询语言 LogsQL 找回它。只有恰好查到一条、正文完全相同，才会输出下方的 `PASS`。

```text
PASS: Vector -> VictoriaLogs -> LogsQL (one matching event)
```

[验证脚本](scripts/smoke-direct.py)使用临时网络和本机随机端口，完成后清理容器与网络。接下来按[单机部署指南](docs/getting-started.md)接入真实文件和 Grafana，再验证[文件轮转](docs/host-log-rotation-recovery.md)后能否查到下一条新日志。

## VVG 主系统文档

按任务直接打开手册。找配置目录、故障索引和历史版本请看[完整文档地图](docs/README.md)。

| 任务 | 入口 |
| --- | --- |
| 接入新服务 | [主机格式](docs/host-log-format-rules.md) · [PHP 预检](docs/php-runtime-preflight.md) · [项目清单](docker-compose/vector/host-automq/README.md) · [Kubernetes](k8s-deployment/README.md) |
| 查应用日志 | [检索大屏导入](docs/grafana-victorialogs-log-search-dashboard-guide.md) · [LogsQL 查询手册](docs/grafana-victorialogs-研发现场日志查询%20&%20过滤手册.md) |
| 分析访问流量 | [Gateway 网关](docs/access-analytics.md) · [NGINX 每域名直写](docs/nginx-direct.md) · [NGINX 多项目](docs/nginx-access.md) · [接入预检](docker-compose/vector/access-analytics/README.md) · [ClickHouse 运维](docs/vector-clickhouse-gateway-runbook.md) |
| 部署监控与告警 | [夜莺部署](docker-compose/nightingale/README.md) · [指标与远写](docs/operations/monitoring.md) · [规则测试](docker-compose/nightingale/monitoring/README.md) |
| 查缺失与延迟 | [服务目录](docker-compose/grafana/service-catalog/README.md) · [轮转漏读](docs/host-log-rotation-recovery.md) · [写入延迟](docs/vector-victorialogs-latency-runbook.md) · [故障索引](docs/troubleshooting.md) |
| 升级与恢复 | [版本巡检与回退](docs/operations/upgrade.md) · [组件与故障记录](docs/operations/lessons.md) · [手动检查版本](https://github.com/seaworld008/vvg-logs-system/actions/workflows/review-versions.yml) |
| AI 辅助排障 | [只读 MCP](docker-compose/mcp-victorialogs/README.md) · [Agent 任务入口](AGENTS.md) · [运维规范](docs/ai-agent-operations-guide.md) |

## VVG 核心架构

**三条主线各自回答一个问题。** 应用日志记录「发生了什么」，Gateway 与 NGINX 的结构化访问事件说明「哪些请求受影响」，指标与告警用来判断「采集和存储是否正常」。三条链路可以分别部署、分别验收。

**日志检索先从直写开始。** 每份文件只交给一个采集器。Vector 将跨多行的异常堆栈合成一条事件，统一字段后直接写入 VictoriaLogs。Grafana 通过 LogsQL 查询。需要跨维护窗口重放时，再将对应来源切到缓冲路径。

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

同一来源的直写与缓冲清单**二选一**。切换时保留采集源 ID、文件指纹和读取位置（checkpoint）。缓冲写满后，采集器会放慢或暂停读取。此时源文件仍可能轮转，恢复重试也可能造成重复。[迁移与对账](docs/vector-064-upgrade.md)

## 为什么选择这套架构

| 现场约束 | 推荐方案 | 代价与验收 |
| --- | --- | --- |
| 主机文件、Java 堆栈、PHP 或 NGINX | [Vector 主机直写](docker-compose/vector/README.md) | 保留独立磁盘队列。验证多行边界、事件时间和轮转后续读 |
| Pod 经常变化，节点会替换 | [DaemonSet 与四条采集路线](docs/log-pipeline-selection.md) | 每节点持久化位点。区分 CRI 分片与应用异常栈，避免重复读取 |
| 后端维护超过本地缓冲，或多个消费组要重放 | [AutoMQ 与对象存储](docs/automq-log-buffer-runbook.md) | 每个项目独立使用消息主题（Topic）、消费组和读取状态。验证断点续传和重放重复，单节点示例不具备集群高可用 |
| 需要按入口、域名和业务码算延迟分布 | [ClickHouse 分析分支](docs/access-analytics.md) | 只保留批准的结构化字段，用原始时间窗对照汇总与明细 |
| 单机容量不足，或整区中断仍要查完整历史 | [VictoriaLogs 分片与双副本](docs/cluster-ha.md) | 分片解决容量，跨区可用性需要独立完整副本、写入复制与读切换 |

先用[容量预算](docs/capacity-planning.md)估算峰值写入、可容忍中断、留存和并发查询。单机容量足够但对可用性要求高，也可以采用两套独立单机。用[双集群实验](docker-compose/victorialogs/cluster-lab/README.md)验证切换和追平，同机实验无法证明真实跨区容灾能力。

## 从报错找到请求

1. **缩小范围。** 在[日志检索大屏](docs/grafana-victorialogs-log-search-dashboard-guide.md)选项目、命名空间和服务，从最近 15 分钟开始。趋势按日志级别分组，明细默认最多展示 500 行，总量用统计查询确认。
2. **找共同特征。** 用原生 Filters 筛字段，用正文条件组合包含、排除和 AND/OR。编辑条件时不发起查询，点击「应用过滤」后再对照趋势、统计和明细。
3. **回查同一请求。** Trace ID 是串联一次请求在不同服务中产生的日志的标识。若正文含可识别的 SkyWalking TID，可跳转 Explore 跨服务检索。保留原时间范围，放宽服务筛选，避免漏掉下游报错。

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

## Gateway 与 NGINX 日志分析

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

### Gateway 网关 · 从延迟分布定位慢接口

![Gateway 合成流量大屏，展示请求总量、成功率、慢请求、延迟分位和接口排行](docs/images/access-overview.png)

看这组**合成流量**。44,173 次调用，平均耗时只有 **180 ms**，P99 却达到 **1,503 ms**。P99 表示约 99% 的请求在这个时长内完成。平均值容易掩盖最慢的那部分请求。先看左下角慢请求排行，再对照右侧的 HTTP 状态码与业务码，最后从明细取 Trace ID 回查日志。

- 图中有 **928 次慢请求**。阈值严格大于 1,000 ms，恰好 1 秒不计入。结算接口被调用也不代表订单已成功。
- Gateway 和 NGINX 增强版各有 13 个概览面板和 8 组共 65 个明细面板。P95、P99 与独立 IP 数是近似值。

### NGINX · 一台主机接入多个域名

从[分域名直写手册](docs/nginx-direct.md)开始。运行 `python3 scripts/ops.py plan nginx-direct` 查看生成、预检和验收入口。HTTP 与 HTTPS 使用同一套 24 字段 JSON，按域名单独落盘。Vector 只读一份文件，分送检索和访问统计。保留原有访问日志。

NGINX 记录 HTTP 请求，关注状态、路径和上游耗时。应用 Gateway 另走[网关链路](docs/access-analytics.md)，按项目解析业务码和调用链。同一次访问可能穿过两层，两边的请求量不能直接相加。

### NGINX · 在多项目中找到异常站点

![多项目 NGINX 合成流量，可按站点、域名和项目筛选](docs/images/nginx-access-overview.png)

同一台网关服务多个站点时，总体成功率可能掩盖某个小站点的异常。固定时间段，按项目、站点和域名逐层筛选，再对照状态码和异常路径。各项目独立写入，查询范围由[多项目清单](docs/nginx-access.md)限定。接入时核对[单行 JSON 格式](docker-compose/vector/nginx-access/log-format.conf)并运行[部署预检](docker-compose/vector/access-analytics/README.md)。错误日志继续走正文检索链路。

**如何控制长时间窗的扫描量？** 两套大屏的总览在 6 小时内查明细，更长窗口依次使用 5 分钟、小时、上海时区自然日汇总。首尾不足一桶的部分回查明细，避免多算边界请求。

<details>
<summary>查看原版 Gateway 大屏和兼容入口</summary>

[原版 Gateway 65 面板](docker-compose/grafana/routes/gateway-clickhouse/README.md)可独立部署。[ClickHouse 运维手册](docs/vector-clickhouse-gateway-runbook.md)

![原版 Gateway 专题分析](docs/images/clickhouse-gateway-overview.png)

</details>

## 监控与告警

[金蝶 ERP 监控案例](docs/cases/kingdee-erp/README.md) · [大屏模板](docs/cases/kingdee-erp/grafana.json)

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
| 访问分析大屏停止更新 | [分析链路规则](docker-compose/vector/access-analytics/alerts.yaml)中的解析拒绝、消费积压和 ClickHouse 写入错误 | 逐段核对接收、解析和写入增量，对照同一时间窗的明细与汇总 |
| 日志突然减少 | [VictoriaLogs 监控](docker-compose/victorialogs/monitoring/README.md)中的写入、拒写、查询并发和磁盘 | 用已知标记核对最新正文与时间，确认丢弃计数没有继续增长 |
| 消费延迟持续上升 | [AutoMQ 规则](docker-compose/automq/monitoring/alert-rules.yml)与[大屏](docker-compose/automq/monitoring/README.md)的 Broker、发送错误和消费进度 | 恢复发送后确认积压持续下降，核对原时间窗是否有遗漏或重放 |
| 采集目标在线，图上却没有新数据 | [远写规则](docker-compose/nightingale/monitoring/alert-rules.yml)中的 HTTP 413、队列停滞、丢弃和指标缺失 | 按目的端检查最新样本时间和发送增量，避免其他队列掩盖故障 |

**如何判断积压已经恢复？** 模板中的 `VMAgentRemoteWriteBacklog` 在单队列待发数据超过 64 MiB 且持续 10 分钟时告警。队列回落到阈值以下只能说明这条告警可以恢复。还需检查最老未发送时间和丢弃计数，确认历史样本已补齐。用[合成样本](docker-compose/nightingale/monitoring/alert-rules.test.yml)验证触发、保持和恢复，通知送达另行验收。为写入器保留独立观测路径，防止远写中断时告警也失去数据。[远写大屏与规则验证](docker-compose/nightingale/monitoring/README.md) · [413 故障处理](docs/operations/monitoring.md)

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

左列直达官方资料。快速验证只需 Vector 和 VictoriaLogs，加入 Grafana 就可以看检索大屏。再根据业务需求选择分析、缓冲和告警组件。

| 组件与官方资料 | 在 VVG 中做什么 | 为什么选它 |
| --- | --- | --- |
| [Vector](https://vector.dev/docs/introduction/) | 读取主机文件与容器日志 | 合并异常堆栈、转换字段、按用途分流。保留读取位置，便于处理重启和轮转 |
| [VictoriaLogs](https://docs.victoriametrics.com/victorialogs/) | 存储和检索日志正文 | 用 LogsQL 先按服务缩小扫描范围，再查关键词、上下文和命中数 |
| [Grafana](https://grafana.com/docs/grafana/latest/) | 查看趋势与排查明细 | 联动时间范围与过滤条件，从异常峰值跳到 Explore 继续查日志 |
| [ClickHouse](https://clickhouse.com/docs/) | 分析 Gateway 和 NGINX 请求 | 列式读取配合分时汇总，按入口、状态码和时间计算调用量与延迟分位数 |
| [AutoMQ](https://docs.automq.com/automq/what-is-automq/overview) | 缓冲写入并支持重放 | 兼容 Kafka 协议，结合对象存储和独立消费组，让下游按自己的进度追赶 |
| [Categraf](https://github.com/flashcatcloud/categraf) | 采集主机指标 | 通过输入插件观察 CPU、内存和应用指标，帮助区分日志异常和主机资源不足 |
| [vmagent](https://docs.victoriametrics.com/victoriametrics/vmagent/) | 抓取和远程写入指标 | 可按目标筛选与重标记指标，持久队列帮助吸收短暂的网络中断 |
| [Prometheus Agent](https://prometheus.io/docs/prometheus/latest/getting_started/) | 在已有 Prometheus 环境转发指标 | 沿用服务发现和抓取规则，将样本远写至集中存储。与 vmagent 按环境选用 |
| [VictoriaMetrics](https://docs.victoriametrics.com/victoriametrics/) | 保存指标时间序列 | 用兼容 PromQL 的查询对比写入、积压和资源变化，为告警提供历史基线 |
| [Nightingale](https://github.com/ccfos/nightingale) | 夜莺看板与告警 | 按业务组配置告警规则、持续时间和接收范围，跟踪触发与恢复 |
| [vmauth](https://docs.victoriametrics.com/victoriametrics/vmauth/) | 控制查询入口 | 在 MCP 路径中限制可访问接口并固定租户，隔离不同环境的读取权限 |
| [mcp-victorialogs](https://github.com/VictoriaMetrics/mcp-victorialogs) | 供 AI 助手只读查日志 | 在仓库模板中限定查询工具、返回行数和超时，避免授予助手写入能力 |

版本以[仓库组件清单](docs/operations/lessons.md)和各目录固定配置为准。Grafana 插件预先校验后只读挂载。官方公开 benchmark 仅供对照测试条件，部署前请用自己的数据复测。

## 按任务使用运维手册

在仓库根目录使用 Python 3.10+ 和独立虚拟环境。将 `performance` 换成 `list` 中的任务名，就能查看对应手册与验收条件。版本检查由操作者手动发起。

```bash
python3 -m pip install -r scripts/requirements-automq.txt
python3 scripts/ops.py list
python3 scripts/ops.py plan performance
python3 scripts/ops.py check
```

## 贡献与许可

欢迎提交可复现的故障样本、接入格式和调优对照。请使用合成数据，附上验证步骤与回退方式。[贡献指南](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [MIT 许可](LICENSE) · [DB-IP 数据归属与许可](k8s-deployment/vector/gateway/geoip/NOTICE.md)
