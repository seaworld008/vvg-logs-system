# 夜莺采集与远写监控

先确认监控数据能到达，再判断队列是否恢复。这里提供夜莺原生大屏和 Prometheus 格式的告警规则。父目录的 Compose 不会自动安装这些文件，也不要求同时部署两类写入器。

## Agent 入口与离线 CI

从仓库根目录执行。Linux 或 WSL 预装 Bash、Node.js、promtool 和常用命令行工具即可，不需要容器、网络、数据源或密钥。

```bash
bash docker-compose/nightingale/monitoring/validate.sh
```

- 只校验大屏是否与生成器一致时执行 `node docker-compose/nightingale/monitoring/render.mjs --check`。修改 [生成器](render.mjs) 后去掉 `--check` 重新生成 [导入文件](remote-write.json)。生成器复用 [AutoMQ 夜莺模板](../../automq/monitoring/nightingale/automq-cluster.json) 的面板外观和数据源变量。
- 修改 [告警规则](alert-rules.yml) 时同步更新 [合成测试](alert-rules.test.yml)。不要用实际抓取内容当测试输入。可用环境变量 `PROMTOOL` 指向本地可执行文件的绝对路径。
- [校验脚本](validate.sh) 检查生成漂移，解析规则和所有面板表达式，执行告警触发、保持、恢复与重置测试，并比对规则名和测试覆盖。面板表达式只在管道中临时包装为记录规则。离线检查不验证 UI、实际数据可达性或通知投递。

## 接入顺序

1. 选择能查询写入器自身指标及目标 `up` 的 Prometheus 兼容数据源。最好由独立采集路径观察写入器，另设外部存活检查。若采集、远写和告警依赖同一条故障链路，告警也可能失去数据。
2. 先按 `count by (cluster, job, instance) (up)` 核对覆盖。模板识别 `vmagent`、以 `-vmagent` 结尾的任务和 `prometheus`。目标健康还覆盖 `nightingale`、`victoriametrics`、`victorialogs`、`automq`、`automq-vector-.*`、`vector-.*`。这些都是示例任务名，不能据此推断已启用某个服务的指标接口。多集群要有稳定的区分标签，或按集群分开评估。
3. 选择实际部署的规则组。默认 `NightingaleWriterJobMissing` 要求两类写入器均有抓取。只部署一种时，在部署副本中移除另一种的缺失判断和专属规则组。普通 Prometheus 自监控没有配置远写时也应排除。若改任务选择器，同步修改规则、生成器和测试。
4. 在夜莺的监控大屏中导入 `remote-write.json`，选择 Prometheus 类型的数据源。先用独立分组预览，检查三个分区、同一任务下不同实例和目的端图例。切换数据源后检查曲线随之变化。空白面板要先查指标是否存在。
5. 规则文件使用 Prometheus `groups/rules` 格式。使用 Prometheus 时将它纳入 `rule_files`。使用夜莺评估时按告警名逐项配置同一数据源、PromQL、每分钟执行、持续时间、级别和摘要，条件为表达式返回序列。不要另加“值大于零”，否则会漏掉 `up == 0`。按实例和队列保留事件标签，选择一个评估入口，避免重复通知。大屏导入不会创建告警。
6. 切换前保留原大屏和规则副本。先验证合成场景，再核对告警恢复和通知路由。回退时只撤销本次新增的规则和大屏或恢复原副本，不清空队列或重置计数器。

## 指标与标签

| 观测项 | 维度与判断 |
| --- | --- |
| `vmagent_remotewrite_pending_data_bytes` | 队列瞬时字节数，带 `url,path`。看绝对值和五分钟 `delta`，负值表示净减少。 |
| `vmagent_remotewrite_bytes_sent_total` | 带 `url`。与积压匹配仅忽略 `path`，保留实例、集群和目的端。 |
| `vmagent_remotewrite_requests_total{status_code="413"}` | 每个目的端单独统计。除了五分钟增量，还检查已有发送历史但此前未见的正值序列。首次采集就有的历史常量不直接报警。长时间断采后再出现仍需核对。 |
| `vm_persistentqueue_bytes_dropped_total` | 使用 `name,path` 标识持久队列，直接检查新增字节，不按 `url` 关联。 |
| `prometheus_remote_storage_samples_*` | 按 `remote_name,url` 区分队列。区分等待、发送、重试、失败和丢弃。版本提供 `reason` 时保留该标签。 |
| `prometheus_remote_storage_queue_highest_sent_timestamp_seconds` | 优先与同队列的 `queue_highest_timestamp_seconds` 相减，缺少时用同实例的 `highest_timestamp_in_seconds` 一对多匹配。只比较非零发送时间戳。过滤、丢弃或失败也可能影响高水位，不能单独证明持久化。 |

抓取时保留一致的 `job,instance` 和附加标签。配置唯一的远写名称，使用稳定、无敏感信息的目的端别名，避免暴露原始地址或把多个目的端合并成一个。告警和图例可能包含采集标签，不对外发布现场导出和截图。计数器先逐序列使用 `rate` 或 `increase` 处理重置。重启间未观测到的增量无法还原。

## 处置和恢复

以下为模板起点，按抓取频率、可用缓冲、正常吞吐和恢复目标调整。五分钟窗口内需要足够的样本。缺少历史时，窗口和 `for` 不保证从启用起已覆盖完整时长。

| 现象 | 先查什么 | 恢复判据 |
| --- | --- | --- |
| 抓取失败或消失 | `up=0` 持续两分钟检查目标、发现和超时。一小时内见过但五分钟无样本的实例单独告警。抓取成功却无队列或发送指标时检查过滤和版本。 | 对照预期目标清单逐个确认连续抓取成功，样本量与耗时合理。历史窗口过期、目标改名或整条队列消失均可能使事件自行结束。长期缺失保护需为每个必需目标增加精确选择器的 `absent_over_time` 或对照独立清单。 |
| 413 或丢弃 | 核对发送批次、代理和接收端请求上限，再查队列磁盘预算及过滤原因。 | 新增拒绝、丢弃和失败停止，发送持续推进，另查受影响时段的数据缺口。 |
| vmagent 积压 | 单队列超过 64 MiB 持续十分钟预警。五分钟持续有积压且无发送增长时检查连接和接收端。发送仍在继续但低于十分钟前同窗口的两成且积压增加时检查性能。 | 在仍有输入时，积压净变化转负并回到常态，吞吐恢复。排除重启、丢弃或输入量骤降造成的假回落。 |
| Prometheus 追赶慢 | 单队列超过一万样本持续十分钟，或时间差超过两分钟持续五分钟。结合重试、分片上限、进程 CPU 与常驻内存判断瓶颈。 | 同一目的端积压和时间差均回落，重试停止，确认下游可查询新样本。 |

变更指标语义前对照 [vmagent 写入实现](https://github.com/VictoriaMetrics/VictoriaMetrics/blob/master/app/vmagent/remotewrite/client.go)、[Prometheus 队列实现](https://github.com/prometheus/prometheus/blob/main/storage/remote/queue_manager.go) 和 [promtool 规则测试格式](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)，并以实际选用版本暴露的指标为准。
