# 文档地图

[在线体验](https://seaworld008.github.io/vvg-logs-system/) · [项目首页](../README.md) · [Gateway 与 NGINX](../README.md#gateway-与-nginx-日志分析) · [性能对照](../README.md#性能优化与实测) · [监控与告警](../README.md#监控与告警) · [English](../README.en.md)

从[第一次写入](getting-started.md)开始。部署清单位于服务目录，手册说明如何选择、验证和回退。历史决策与版本复盘保留当时的版本号，当前部署参数以实际清单为准。

[Vector 0.64 升级与队列对账](vector-064-upgrade.md) · [NGINX 源地址透传验收](nginx-access.md#共享型-elb-与-ingress-源地址)

## Agent 维护入口

[按任务导航](../AGENTS.md) · [组件与故障索引](operations/lessons.md) · [手动巡检和升级](operations/upgrade.md) · [夜莺部署](../docker-compose/nightingale/README.md) · [指标与告警](operations/monitoring.md)

## 选择路径

| 要解决的问题 | 入口 | 交付边界 |
|---|---|---|
| 单机检索 | [VictoriaLogs](../docker-compose/victorialogs/README.md) · [Vector](../docker-compose/vector/README.md) · [Grafana](../docker-compose/grafana/README.md) | 单组件 Compose 与最小回放 |
| Kubernetes 应用和 Gateway | [四路线决策表](log-pipeline-selection.md) · [Kubernetes 部署](../k8s-deployment/README.md) | 两份 containerd 直写源及其缓冲派生版本。Docker CRI 兼容路径仅限 VVG 直写 |
| 多项目主机 | [清单](../docker-compose/vector/host-automq/README.md) · [拓扑](host-vector-topology.md) · [标签](log-project-naming-and-labels.md) · [生命周期](host-log-inventory-lifecycle.md) | 项目隔离与单文件所有权 |
| Gateway 和 NGINX | [访问分析](access-analytics.md) · [多项目 NGINX](nginx-access.md) · [渲染与部署预检](../docker-compose/vector/access-analytics/README.md) · [数据库](../docker-compose/clickhouse/README.md) | 原文与结构化事件分流，独立 SQL 与面板 |
| 跨区容灾 | [容量预算](capacity-planning.md) · [集群架构](cluster-ha.md) · [故障实验](../docker-compose/victorialogs/cluster-lab/README.md) | 生产参考方案和本机双集群验证，非多机交付包 |
| 多消费者重放 | [AutoMQ 部署](../docker-compose/automq/README.md) · [缓冲手册](automq-log-buffer-runbook.md) | 单节点示例与迁移门禁 |
| AI 检索 | [只读 MCP](../docker-compose/mcp-victorialogs/README.md) · [自动化规范](ai-agent-operations-guide.md) | 固定租户与白名单 |

## 从故障出发

- **没有日志**。先对照[采集覆盖](service-coverage.md)、[服务目录](../docker-compose/grafana/service-catalog/README.md)和[轮转位点](host-log-rotation-recovery.md)，再按[历史补采](host-log-history-backfill-runbook.md)处理缺口。
- **正文不对**。看[格式与多行](host-log-format-rules.md)、[PHP 预检](php-runtime-preflight.md)、[迁移复盘](host-log-migration-lessons.md)和[内存与恢复](vector-memory-and-recovery-runbook.md)。
- **写入变慢**。看[采集延迟](vector-victorialogs-latency-runbook.md)、[共享主机](shared-host-load-runbook.md)、[资源调优](performance-tuning-balanced-load-runbook.md)和[ClickHouse 运维](vector-clickhouse-gateway-runbook.md)。
- **查询或界面异常**。看[使用速查](grafana-victorialogs-研发现场日志查询%20&%20过滤手册.md)、[大屏指南](grafana-victorialogs-log-search-dashboard-guide.md)、[查询性能](grafana-victorialogs-query-performance-runbook.md)与[故障排查](troubleshooting.md)。
- **值班与变更**。看[原文监控](../docker-compose/victorialogs/monitoring/README.md)、[队列监控](../docker-compose/automq/monitoring/README.md)、[旧系统退役](elk-retirement-and-victorialogs-capacity-runbook.md)。退役要单独批准和备份。

## 仓库结构与验证边界

| 路径 | 职责 |
|---|---|
| `docker-compose/<service>/` | 宿主机运行配置。单机与实验配置隔离 |
| `k8s-deployment/vector/` | 采集基线和派生清单，按来源区分 |
| `scripts/access/` | 访问分析的路由、所有权、汇总、查询和原生面板生成 |
| `scripts/tests/` | 不依赖生产端点的回归样本和配置断言 |
| `docs/decisions/` | [分析存储](decisions/0001-vector-clickhouse-gateway.md) · [集中缓冲](decisions/0002-automq-object-storage-log-buffer.md) · [目录规则](decisions/0003-service-oriented-log-deployment-layout.md) · [扩容与副本](decisions/0004-access-and-ha.md) |
| `docs/archive/plans/` | 早期设计留档，当前操作以服务目录及运行手册为准 |
| `docs/releases/` | [本次变更](releases/v0.18.2.md) · [上一版本](releases/v0.18.1.md) · [全部版本](https://github.com/seaworld008/vvg-logs-system/releases) |

单机默认 VictoriaLogs `v1.56.0`，MCP 配置中的 vmauth `v1.158.0` 保持独立。集群实验对照 2026-12-16 官方文档锁定 `v1.56.0` 与 `v1.158.0`。升级前按版本差异核验内部路由、告警标签和慢查询字段。不能把隔离实验结果直接当作真实区域切换、合规或 SLA 验收。
