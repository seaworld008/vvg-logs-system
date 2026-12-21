# 金蝶 ERP 审核慢时，如何把日志和数据库指标对到同一时段

业务人员反馈销售出库单审核偶尔很慢。值班人员首先要确认，慢的是哪个请求，数据库当时是否有阻塞，还是历史上一次执行耗时较长。这个案例展示了如何从 VVG 的请求日志出发，用已有的指标缩小排查范围。

[Grafana 仪表盘 JSON](grafana.json) · [夜莺原生仪表盘 JSON](nightingale.json) · [返回 VVG](../../../README.md)

图中数据为隔离环境生成的合成样本。模板使用虚构的客户、主机和 SQL 对象，未附带现场配置、凭据或告警规则。

![Grafana 总览，光标所在时间的连接数与图例最新值对照](../../images/kingdee-overview.png)

## 在 Grafana 中对照历史采样和最新值

Grafana 和夜莺各有 132 张可交互时序图，其中 39 张紧凑面板同时显示最新值。以总览中的「用户连接」为例，上图光标停在 09:20，提示框显示当时有 37 个连接。图例里的 `Last *` 为 31，表示所选时间范围内最后一个非空采样值。移动光标时，提示框跟着采样点变化，图例仍显示 31。

复用时给有历史曲线的指标选择 **Time series** 和范围查询，启用悬停提示。图例选择 `Last *`，对应 JSON 中的 `lastNotNull`。把光标移到两个相隔数分钟的位置，核对时间、数值和单位，再看相邻图的十字线是否对齐。即使两次采样数值相同，提示框的时间也应变化。

「表单 P95 · 5m」只查询当前窗口，保留 **Stat** 单值卡。没有请求时显示横线。查看历史 P95 可用总览中的「金蝶响应时间」。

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

两个模板使用独立的 Prometheus 兼容只读数据源访问同一组指标，日志继续由 VVG 的 VictoriaLogs 提供。夜莺原生模板不需要浏览器访问 Grafana。模板不安装采集器，不修改数据库，也不创建告警。

1. 在本地复制模板，为每个客户设置独立的仪表盘标识和受限数据源。由服务端限定客户与实例，禁止从浏览器改写授权范围。先用该数据源查 `up`，确认只有目标主机允许的任务。再验证其他客户的查询返回空结果。
2. 核对 `windows_exporter` 和 `vmagent` 的抓取标签。检查 `windows_mssql_*`、`windows_iis_*`、`windows_cpu_time_seconds_total` 和 `vmagent_remotewrite_*`。金蝶自定义采集还要提供 `kingdee_sql_*`、`kingdee_iis_*`、`kingdee_dynamicform_*`、`kingdee_web_*`、`kingdee_service_up` 和 `kingdee_collector_timestamp_seconds`。按 `operation` 检查 `kingdee_module_*` 下的缓存、次数、耗时、CPU、逻辑读和最近一次记录。
3. 在两份副本中用 JSON 工具替换 PromQL 中的示例标签 `demo-erp` 和 `DEMO-ERP-01`，按实际值转义。Grafana 的数据源 UID 为 `erp-demo-metrics`。夜莺原生模板的数字 0 是占位符，需遍历 `configs.panels` 及折叠分区内的 `panels`，将非分组面板的 `datasourceValue` 与查询的 `datasource.id` 一并换成只读数据源 ID。不要全局替换数字 0，阈值和状态映射也会用到它。
4. 逐一核实对象的实际类型、完整名称、对象 ID 和业务别名，对齐对象资料映射。保留本地导出作为回退点。Grafana 先导入临时目录，夜莺在目标业务组选择「导入夜莺仪表盘 JSON」，首次验收保持非公开。分别核对时间窗口、四行对象、空值和数据源范围。若需回退，恢复对应平台原版本并核对分享权限。
5. 现场副本和分享地址留在授权环境，仓库只保留示例标签、虚构对象和合成样本。需要匿名分享时单独审批访问范围和有效期，失效前可在夜莺注销链接。

## 如何读图和验收分享页

点击图表标题旁的信息图标或悬停，查看指标来源、计算方式和解读边界。下图摘录了夜莺三个面板的说明。

![物理内存、SQL 文件写延迟和最长阻塞时间的说明](../../images/kingdee-tips.png)

- **总览与联动**。夜莺默认展开总览，其他五区点标题展开。夜莺 9.4 的共享十字线覆盖所有已加载曲线，屏幕外的图也会参与。对比时只展开相关分区，结束后收起。
- **对象表**。夜莺用 `operation` 外连接各列，给对象资料留出剩余宽度，窄屏自动换行。在普通视图与放大视图分别核对四行、单位、最近一次耗时和距今。Grafana 的对象资料从业务名称悬停查看。Grafana 的六张状态时间线在夜莺显示为当前状态条，历史可用时长不能从当前状态推断。
- **分享页**。夜莺生成有期限的匿名链接时选暗色，保留系统生成的完整地址。已有查询串时可追加下列参数，已有同名参数要覆盖。全屏模式保留页头、时间选择和变量区域，默认北京时间最近十分钟，每分钟刷新。只读界面不能代替服务端数据隔离。

```text
&themeMode=dark&viewMode=fullscreen&__show_header=true&__show_variables=true&__readonly=true&__from=now-10m&__to=now&__refresh=60&__timezone=Asia%2FShanghai
```

在系统偏好浅色的未登录浏览器验证分享页，切换到最近六小时，再切回十分钟。检查 SQL、IIS、Windows、对象表和采集器，确认浏览器不向 Grafana 发请求。无表单请求时耗时图可以为空，先查请求量和日志完整性。

## 验证与来源

Grafana 13.4.0 和夜莺 9.4.0 各有 6 个分区、147 个非分组面板、262 条查询。运行 `python3 -m unittest discover -s scripts/tests -p 'test_ops.py'` 检查模板结构、说明、查询范围、悬停选项、图例和布局重叠。静态校验通过后，按[采集和远写核查步骤](../../operations/monitoring.md)确认数据确实到达，并测试无执行、计数回落、缓存丢失、采集失败和过期快照。

核对计算口径时，参考 [Prometheus 的 rate 和 increase](https://prometheus.io/docs/prometheus/latest/querying/functions/)、[SQL Server 锁计数器](https://learn.microsoft.com/en-us/sql/relational-databases/performance-monitor/sql-server-locks-object)、[缓冲池计数器](https://learn.microsoft.com/en-us/sql/relational-databases/performance-monitor/sql-server-buffer-manager-object)、[Windows 性能排查指南](https://learn.microsoft.com/en-us/troubleshoot/windows-server/performance/troubleshoot-performance-problems-in-windows)及 [windows_exporter 网卡指标](https://github.com/prometheus-community/windows_exporter/blob/master/docs/collector.net.md)。计数器增量按时间窗口估计，边界可能出现小数。保留[社区面板来源对照](sources.md)供后续核对和升级。
