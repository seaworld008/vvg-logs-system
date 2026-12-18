# 金蝶 ERP 审核慢时，如何把日志和数据库指标对到同一时段

业务人员反馈销售出库单审核偶尔很慢。值班人员首先要确认，慢的是哪个请求，数据库当时是否有阻塞，还是历史上一次执行耗时较长。这个案例展示了如何从 VVG 的请求日志出发，用已有的指标缩小排查范围。

[Grafana 仪表盘 JSON](grafana.json) · [夜莺链接模板](nightingale.json) · [返回 VVG](../../../README.md)

图中数据为隔离环境生成的合成样本。模板使用虚构的客户、主机和 SQL 对象，未附带现场配置、凭据或告警规则。

![Grafana 中的 ERP 运行总览，使用合成指标](../../images/kingdee-overview.png)

## 一次排查怎么做

1. **找请求。** 在 [VVG 日志检索](../../grafana-victorialogs-log-search-dashboard-guide.md)按业务时间、服务和已有的请求标识定位访问记录，查看入口、状态码、开始和结束时间。若接入了[访问分析](../../access-analytics.md)，再比较相同路径的其他请求。仅有指标时先记录缺少的请求证据。
2. **对时间。** 全部使用北京时间。假设采集快照为 10:06，IIS 动态表单的五分钟统计覆盖 10:00 至 10:05。对照图取 SQL 指标前移一分钟的五分钟窗口。相邻快照有重叠，不能累加请求数。
3. **查阻塞。** 同时查看最长阻塞、架构锁等待、反写对象耗时、数据库文件写延迟及写入次数。如果写延迟上升而操作次数很少，先检查分母。需要认定阻塞源时，还要核对当时的会话、等待资源和阻塞链。
4. **排除旧值。** 如果出库触发器最近一次耗时很长，但距上次执行已超过两小时，且当前十分钟没有执行，该值无法解释刚才的卡顿。现场复查中，表单耗时和数据文件写等待曾在相近时间升高，但峰值不同步，未采到同期阻塞或四个对象的新执行。证据不足以归因于某个触发器或磁盘。

## 六个分区，各回答一个问题

| 分区 | 关注点 |
| --- | --- |
| 总览 | 核心服务是否连续可用，数据库负载、主机资源与表单耗时是否同时变化 |
| SQL Server | 锁竞争、死锁、编译、内存授权、索引访问、tempdb 与事务日志是否异常 |
| 金蝶功能与业务 | 哪些反写对象在本窗口内执行，平均耗时、CPU 和逻辑读有何变化 |
| IIS | 访问量、队列、工作进程、应用池回收和错误如何变化 |
| Windows Server | CPU 队列、可用内存、分卷 IOPS、网络丢弃与 TCP 重传是否恶化 |
| 采集器 | 采样是否新鲜，远写是否积压，哪些指标被采集端过滤 |

![金蝶销售反写与余额计算的四对象对照表及趋势，使用合成指标](../../images/kingdee-modules.png)

## 对象统计的边界

| operation | 业务名称 | SQL Server 类型 |
| --- | --- | --- |
| `balance` | 客户可用余额计算 | 存储过程 |
| `contract` | 销售合同与订单反写 | 存储过程 |
| `delivery` | 发货通知单反写 | 触发器 |
| `outbound` | 销售出库单反写 | 触发器 |

采集器按数据库和对象 ID 从[存储过程缓存](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-procedure-stats-transact-sql)和[触发器缓存](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-trigger-stats-transact-sql)汇总各执行计划。本例每 60 秒更新，vmagent 每 30 秒抓取。两次抓取可能来自同一快照。

- 每次平均耗时等于十分钟累计耗时增量除以对象执行次数增量。CPU 同理，并行执行时可高于耗时。逻辑读按页计，与物理 IOPS 含义不同。
- 一次触发可以处理多行，一张单也能多次触发。发货反写可能调用合同反写和余额计算，父子调用存在重叠。不要把次数当成审核单数或将耗时相加。
- 先判采集成功与快照新鲜度。快照超过 180 秒或 SQL 采集失败显示“采集异常”。无缓存、计数回落和窗口无执行分别标记。无有效分母时均值留空。重编译和部分计划淘汰可能无法从计数器完全恢复，重置窗口不可用于慢对象比较。
- 表单 P95 只反映 IIS 请求。没有逐次执行数据时无法计算各 SQL 对象真实的 P95、P99 或最大耗时。分钟采样也可能遗漏短阻塞。需要更细证据时参考[金蝶应用性能监控日志](https://help.open.kingdee.com/dokuwiki/doku.php?id=应用性能监控日志)和[微软阻塞诊断指南](https://learn.microsoft.com/en-us/troubleshoot/sql/performance/understand-resolve-blocking)。

## 如何复用本例

本例假设已有 Windows Exporter、金蝶自定义采集、vmagent 和 VictoriaMetrics。VVG 的日志链路继续使用 VictoriaLogs。Grafana 通过独立只读的 Prometheus 兼容数据源查询指标，[夜莺](../../../docker-compose/nightingale/README.md)引用同一份 Grafana 大屏。两份 JSON 不安装采集器，也不修改 SQL Server。

1. 在本地复制模板。为每个客户使用独立、受限制的数据源。用真实值替换 Grafana 示例中的数据源 UID `erp-demo-metrics`、客户标签 `demo-erp` 和主机标签 `DEMO-ERP-01`，同时核对两个任务 `windows_exporter`、`vmagent` 的标签。使用 JSON 工具修改字段，避免对含转义字符的值做全文替换。查询里的标签只是筛选条件，仍须在数据源或授权代理上强制限定范围。
2. 核对 `windows_mssql_*`、`windows_iis_*`、`windows_cpu_time_seconds_total` 和 `vmagent_remotewrite_*` 等指标。金蝶侧另需 `kingdee_sql_*`、`kingdee_iis_*`、`kingdee_dynamicform_*`、`kingdee_web_*`、`kingdee_service_up` 和 `kingdee_collector_timestamp_seconds`。对象指标前缀为 `kingdee_module_`，保留 `operation` 维度，提供 `cached`、`executions_total`、`elapsed_seconds_total`、`cpu_seconds_total`、`logical_reads_total`、`last_seconds` 和 `last_age_seconds`。缺少自定义指标时不能宣称已覆盖金蝶业务。
3. 为新客户设置唯一仪表盘 UID。核对数据库名和 ID、业务名称映射、隐藏列“对象资料”中的四个示例对象和 ID。用临时目录导入，悬停检查映射、单位和空闲时的显示。移入团队目录前核对权限，保留原看板备份。Grafana 的 [My team folders](https://grafana.com/docs/grafana/latest/administration/team-management/team-folders/) 根据团队归属展示。
4. 在夜莺选定有权访问的业务组，选择“导入 → Grafana 仪表盘链接（推荐）”，填入实际大屏链接。也可先替换夜莺 JSON 的 `ident` 与 `configs.iframe_url`，再用“导入夜莺仪表盘 JSON”。保留非公开设置。要求浏览器可访问两端、Grafana 允许受信任站点嵌入且查看者具备相应权限。不要用公开链接、凭据或 URL 令牌绕过登录。
5. 夜莺可能覆盖内嵌页面时间。分享时用 `/dashboards/<夜莺编号>?__from=now-10m&__to=now&__refresh=60`，核实两端都是近十分钟、每分钟刷新。若无法加载，先检查两端授权和嵌入策略。需要回退时仅撤下新入口、恢复原 Grafana 版本与目录，不改动采集服务。

## 验证与来源

本例用 Grafana 13.4.0、VictoriaMetrics 1.158.0 验证六区模板，在夜莺 9.4.0 验证同源链接。隔离环境使用合成指标实查 262 条查询，并检查了无执行、计数回落、缓存丢失、采集失败和过期快照。复用时请再按[采集和远写核查步骤](../../operations/monitoring.md)确认实时覆盖。

参考并适配 Grafana 社区的 [MSSQL 25883](https://grafana.com/grafana/dashboards/25883-mssql-windows-exporter/)、[Windows 24390](https://grafana.com/grafana/dashboards/24390-windows-exporter-dashboard-2025/)、[Windows 14694](https://grafana.com/grafana/dashboards/14694-windows-exporter-dashboard/) 和 [IIS 26088](https://grafana.com/grafana/dashboards/26088-windows-exporter-iis/)。原模板编号与面板标题保存在对应图表说明中。
