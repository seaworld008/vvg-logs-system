# 组件与故障索引

由 `ops/components.yaml` 和 `ops/lessons.yaml` 生成。编辑源文件后执行 `python3 scripts/ops.py render`。

## 已验证版本

| 组件 | 基线 | 候选范围 | 手册 |
|---|---|---|---|
| [vector](https://github.com/vectordotdev/vector/releases) | 0.64.0 | 正式发布 | [操作](../../docs/vector-064-upgrade.md) |
| [victorialogs](https://github.com/VictoriaMetrics/VictoriaLogs/releases) | 1.56.0 | 正式发布 | [操作](../../docker-compose/victorialogs/README.md) |
| [grafana](https://github.com/grafana/grafana/releases) | 13.4.0 | 正式发布 | [操作](../../docker-compose/grafana/README.md) |
| [vl-plugin](https://github.com/VictoriaMetrics/victorialogs-datasource/releases) | 0.36.1 | 正式发布 | [操作](../../docker-compose/grafana/README.md) |
| [business-text](https://grafana.com/grafana/plugins/marcusolsson-dynamictext-panel/) | 6.3.1 | 正式发布 | [操作](../../docs/grafana-victorialogs-log-search-dashboard-guide.md) |
| [clickhouse-plugin](https://github.com/grafana/clickhouse-datasource/releases) | 4.25.0 | 正式发布 | [操作](../../docker-compose/grafana/routes/gateway-clickhouse/README.md) |
| [clickhouse](https://github.com/ClickHouse/ClickHouse/releases) | 26.11.22.26 | 26.11 | [操作](../../docs/vector-clickhouse-gateway-runbook.md) |
| [automq](https://github.com/AutoMQ/automq/releases) | 1.7.5 | 正式发布 | [操作](../../docs/automq-log-buffer-runbook.md) |
| [mcp-victorialogs](https://github.com/VictoriaMetrics/mcp-victorialogs/releases) | 1.11.0 | 正式发布 | [操作](../../docker-compose/mcp-victorialogs/README.md) |
| [vmauth](https://github.com/VictoriaMetrics/VictoriaMetrics/releases) | 1.158.0 | 正式发布 | [操作](../../docker-compose/mcp-victorialogs/README.md) |
| [vmagent](https://github.com/VictoriaMetrics/VictoriaMetrics/releases) | 1.158.0 | 正式发布 | [操作](../../docs/operations/monitoring.md) |
| [victoriametrics](https://github.com/VictoriaMetrics/VictoriaMetrics/releases) | 1.158.0 | 正式发布 | [操作](../../docker-compose/nightingale/README.md) |
| [nightingale](https://github.com/ccfos/nightingale/releases) | 9.4.0 | 正式发布 | [操作](../../docker-compose/nightingale/README.md) |
| [mysql](https://dev.mysql.com/doc/relnotes/mysql/8.4/en/) | 8.4.13.1 | 8.4 | [操作](../../docker-compose/nightingale/README.md) |
| [redis](https://github.com/redis/redis/releases) | 8.12.2 | 正式发布 | [操作](../../docker-compose/nightingale/README.md) |
| [prometheus](https://github.com/prometheus/prometheus/releases) | 3.17.0 | 正式发布 | [操作](../../docs/operations/monitoring.md) |
| [categraf](https://github.com/flashcatcloud/categraf/releases) | 0.5.28 | 正式发布 | [操作](../../docs/operations/monitoring.md) |

## 按症状查找

- [抓取目标正常，远写返回 413，持久队列接近上限](#remote-write-413)
- [Broker 已健康但采集堆积，消费组 lag 很低](#broker-reconnect)
- [切换窗口调用量偏高，消费重连后出现重复明细](#replay-duplicates)
- [升级后部分 sink 出现 SASL 失败或 ClickHouse HTTP 403](#secret-line-ending)
- [容器工作集超过内存上限的 95%，发送队列很小](#collector-memory)
- [旧 Windows 启动新版 Categraf 返回错误 193](#windows-193)
- [Agent 升级后服务就绪但 instance 标签或抓取目标发生变化](#agent-v3)
- [目录数据源通用健康探测出现 400，但检索大屏仍可用](#grafana-catalog)
- [金蝶审核慢，但 SQL Server 对象最近一次耗时可能早于反馈时段](#erp-audit-window)
- [用户连接卡有波形，但移动光标无法读出历史采样时间和数值](#erp-grafana-hover)
- [外部查看者打不开内嵌图，或移动光标时所有已加载曲线同时刷新导致卡顿](#erp-native-sharing)
- [NGINX 访问面板出现应用业务码、租户或同一请求被计数两次](#nginx-http-vs-application)
- [镜像已经更新但界面仍旧，或正文有错误而面板显示为零](#dashboard-upgrade-drift)
- [数据源健康但面板间歇报错 164，不能修改 max_execution_time](#clickhouse-grafana-timeout)

### remote-write-413

- **现象**　抓取目标正常，远写返回 413，持久队列接近上限
- **取证**　对齐入口 access log、按状态分组的请求计数、队列写入和读取字节及最老样本时间。
- **处理**　核对实际写入路径的请求体限制和发送块大小，沿用代理鉴权和转发参数，测试后平滑加载。
- **验收**　2XX 持续增长，413 和磁盘丢弃计数停止增长，积压下降且最新时间逐渐追平。
- **回退**　恢复原 location 和发送参数，保留队列目录及 URL，记录历史丢弃的时间范围。

[vmagent 手册](../../docs/operations/monitoring.md)

### broker-reconnect

- **现象**　Broker 已健康但采集堆积，消费组 lag 很低
- **取证**　对比两个时间点的生产者发送量、磁盘缓冲、分区末端、组提交位点和实际最新日志。
- **处理**　验证监听器、leader、认证和组成员，先恢复停滞的消费者，再逐节点恢复确认卡住的生产者。
- **验收**　各分区持续推进，缓冲回落，按源时间复查切换窗口的重复和差集。
- **回退**　暂停扩面，保留队列和对象，按一致的 KRaft、运行配置与镜像恢复方案执行。

[automq 手册](../../docs/automq-log-buffer-runbook.md)

### replay-duplicates

- **现象**　切换窗口调用量偏高，消费重连后出现重复明细
- **取证**　同一时间窗口按 Topic、分区、offset 分组，缺少位点时比较请求 ID、毫秒时间和请求字段。
- **处理**　区分位点重放、业务重试和标识复用，保留可复核的汇总差异。历史修订先评估物化视图的级联影响。
- **验收**　再选一个完整窗口，对比原始文件、消息和明细的多重集合，分别报告重复与缺失。
- **回退**　暂停补写或清理，隔离候选表，恢复原视图指向和同一版本的数据副本。

[clickhouse 手册](../../docs/vector-064-upgrade.md)

### secret-line-ending

- **现象**　升级后部分 sink 出现 SASL 失败或 ClickHouse HTTP 403
- **取证**　分身份检查文件字节数、末尾 CR/LF 和容器内挂载摘要，结果只记录是否符合约定。
- **处理**　核实单行约定后由密钥源重新生成，修正生成脚本，逐个挂载并验证。
- **验收**　每个 sink 确认写入，按消息和目标记录对账后决定补采范围。
- **回退**　恢复配套版本和原密钥引用，保留消费位点。

[vector 手册](../../docs/vector-064-upgrade.md)

### collector-memory

- **现象**　容器工作集超过内存上限的 95%，发送队列很小
- **取证**　对照两节点的 RSS、匿名大页、文件缓存、吞吐、重启和 OOM 时间线。
- **处理**　核对调度余量，分步修改资源与镜像。单独复测每一步，记录大页假设。
- **验收**　比较相同负载及预热时间下的绝对值，复查高峰和长时趋势。
- **回退**　按单节点恢复原资源模板，保留 state 和文件指纹。

[vector 手册](../../docs/vector-memory-and-recovery-runbook.md)

### windows-193

- **现象**　旧 Windows 启动新版 Categraf 返回错误 193
- **取证**　核对官方包、远端文件哈希、PE 架构与子系统版本，对照同包在已支持系统的试运行。
- **处理**　在独立目录先运行版本查询，记录最低系统约束，单列待升级主机。
- **验收**　校验原服务在线和最近 CPU、内存、运行时长样本，版本列单独验收。
- **回退**　试运行失败沿用原服务；已切换则恢复旧程序和自定义采集配置。

[categraf 手册](../../docs/operations/monitoring.md)

### agent-v3

- **现象**　Agent 升级后服务就绪但 instance 标签或抓取目标发生变化
- **取证**　逐标签比较目标集合，区分原有不可达、端口规范化与新增异常。
- **处理**　使用 --agent 并按原目标的默认端口语义校正重标记，先在隔离输出验证。
- **验收**　核对目标集合、样本连续性、远写失败增量及旧仪表盘查询。
- **回退**　恢复原版启动参数、镜像与配套抓取规则。

[prometheus 手册](../../docs/operations/monitoring.md)

### grafana-catalog

- **现象**　目录数据源通用健康探测出现 400，但检索大屏仍可用
- **取证**　对照切换前状态、目录自身健康端点及各字段查询，核对签名和预加载日志。
- **处理**　验证真实下拉、过滤、重置和目录刷新，记录通用探测差异并追踪。
- **验收**　服务集合与预期一致，目标服务日志正文和高亮可见。
- **回退**　恢复同一版本的 SQLite、外置插件、目录服务和 Grafana 镜像。

[grafana 手册](../../docker-compose/grafana/service-catalog/README.md)

### erp-audit-window

- **现象**　金蝶审核慢，但 SQL Server 对象最近一次耗时可能早于反馈时段
- **取证**　对齐请求日志、IIS 五分钟窗口截止点、对象执行增量、阻塞与文件写等待。
- **处理**　先排除过期采样和缓存重置。分开查看嵌套对象，避免合计耗时或按次数推算单据量。
- **验收**　无执行时均值留空，最近耗时与距今并列，夜莺与 Grafana 使用同一时间范围。
- **回退**　移除新增入口并恢复原仪表盘版本和权限，保留采集链路。

[grafana 手册](../../docs/cases/kingdee-erp/README.md)

### erp-grafana-hover

- **现象**　用户连接卡有波形，但移动光标无法读出历史采样时间和数值
- **取证**　检查面板类型、查询模式、提示开关与图例计算方式。Stat 的迷你波形只展示趋势。
- **处理**　对已有历史数据的卡片使用 Time series 范围查询，图例显示最后一个非空值。保留单位、颜色和单点指标。
- **验收**　在两个采样点核对时间与数值，检查共享十字线和图例。确认无请求的表单 P95 仍显示横线。
- **回退**　恢复改动前的仪表盘导出，核对 UID、目录、标签和查询，不改采集配置。

[grafana 手册](../../docs/cases/kingdee-erp/README.md)

### erp-native-sharing

- **现象**　外部查看者打不开内嵌图，或移动光标时所有已加载曲线同时刷新导致卡顿
- **取证**　核对浏览器请求的目标、已加载曲线数量、共享十字线范围和悬停提示。
- **处理**　使用受限只读源和原生面板，默认只展开总览，按需展开相关分区。按实际查询编写指标说明。
- **验收**　未登录浏览器可按授权查看暗色页面、切换时间，展开分区后时序值与对象表正常，收起后联动曲线减少。
- **回退**　恢复原生大屏备份及原分享权限，失效链接单独注销，保留采集与告警配置。

[nightingale 手册](../../docs/cases/kingdee-erp/README.md)

### nginx-http-vs-application

- **现象**　NGINX 访问面板出现应用业务码、租户或同一请求被计数两次
- **取证**　核对实际文件内容、读取者、入口域名、请求 ID 和应用 Trace，分别定位分析表及查询。
- **处理**　按来源独立采集。每域名的 HTTP 与 HTTPS 各追加一次 JSON，应用 Gateway 继续按项目解析业务码。
- **验收**　用合成请求对照原日志、新 JSON、检索正文和分析明细。检查站点错配、脱敏与去重数。
- **回退**　恢复原站点配置，平滑加载并排空新增队列，保留文件及位点。

[vector 手册](../../docs/nginx-direct.md)

### dashboard-upgrade-drift

- **现象**　镜像已经更新但界面仍旧，或正文有错误而面板显示为零
- **取证**　分别核对大屏定义、实际数据源、运行采集规则、日志字段与级别，不用跨环境修订号判断。
- **处理**　保留现场 UID 和历史查询入口，先用副本验证解析和查询，再按归属逐项切换。
- **验收**　检查正文搜索、空条件恢复、错误级别与原文件同窗对账。数据源健康后再执行实际并发查询。
- **回退**　仅回退异常层，恢复对应定义或配置。确认磁盘队列和当前位点，不重放原目录。

[grafana 手册](../../docs/nginx-direct.md)

### clickhouse-grafana-timeout

- **现象**　数据源健康但面板间歇报错 164，不能修改 max_execution_time
- **取证**　比对实际 Grafana 查询、连接池旧会话、只读账号授权、驱动超时与 ClickHouse 设置约束。
- **处理**　保留只读和表级授权，只允许在上限内变更必要的超时设置。等待连接池更新。
- **验收**　通过 Grafana 并发执行变量与面板 SQL，再核对非授权写入仍被拒绝。
- **回退**　恢复原有设置约束和数据源，不给查询账号授写权限。

[clickhouse 手册](../../docs/nginx-direct.md)
