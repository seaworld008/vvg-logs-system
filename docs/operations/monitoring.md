# 夜莺、采集器与远写故障处理

从[夜莺部署目录](../../docker-compose/nightingale/README.md)启动隔离环境，按[版本与升级顺序](upgrade.md)核对镜像和服务归属。节点监控、集群指标和 VVG 日志各自验收。使用 [远写规则与大屏](../../docker-compose/nightingale/monitoring/README.md) 复现以下场景。

## 先画清数据去向

| 来源 | 验收入口 | 常见误判 |
|---|---|---|
| 主机 Categraf | 服务对应的二进制版本、主机别名、CPU、内存、运行时长、定制脚本采样 | 保留旧版的节点也可能显示在线 |
| Kubernetes vmagent 或 Prometheus Agent | 活跃目标集合、远写请求、持久队列、下游样本时间 | 目标全绿时远写仍可能返回 413 |
| Broker 监控 vmagent | 独立抓取配置、Broker 及 Vector targets、VictoriaMetrics 中各实例的序列 | 其他目的端持续成功可能掩盖单队列停滞 |
| 夜莺服务端 | Web 接口、用户和规则数量、测试告警、写入回读 | 进程就绪只证明服务启动，需再查下游 |
| 依赖库 | MySQL 表与迁移、Redis 持久化和连接、VictoriaMetrics 写入和历史样本 | 数值相等时仍要验证数据源权限和业务组映射 |

### 主机和集群分批更新

- Linux 用 `systemctl show -p FragmentPath -p WorkingDirectory -p MainPID categraf` 确认实际目录。Windows 用 `Get-Service *categraf*` 核对服务，按本机服务配置定位程序。对照发行包架构及哈希，在独立目录运行 `categraf --version`，对比旧配置和自定义输入。保护采集脚本、服务用户和目录权限。命令行可能带认证参数，输出只在本地检查。
- 先验证一台同系统节点，再按环境和平台分批。替换前留一份原二进制及配置。失败时恢复原服务并检查后端最新指标。遇 Windows 193 先检查 PE 架构、子系统版本、传输完整性及官方兼容说明；保留失败样例，登记原版本仍在线。不可达主机从已授权的中转路径复核目标身份。
- Prometheus 2.x Agent 迁移到 3.x 时核对 [迁移说明](https://prometheus.io/docs/prometheus/latest/migration/)。检查 `--agent`、显式默认端口和 `instance` 标签。对比每个 job、instance、目标地址与状态，单列原有 JVM 失败与新增异常。先预拉，在隔离输出检查，再按副本滚动。共享同一 hostPath 队列的单副本保持单写者，切换后核对目录、URL 和读取字节。
- 夜莺依赖升级前验证 MySQL 同系列补丁和备份恢复、Redis AOF/RDB 加载与旧版回退、VictoriaMetrics 数据副本及容量。对照历史查询、用户和告警规则。逐项预演并固定版本，停止写入后做最后一致性备份。按实际依赖关系先验收存储，再恢复夜莺写入和告警。先验证无通知的隔离副本。

## 远写 413 与积压

一次升级前，采集器 targets 正常，入口连续返回 413。持久队列达到上限后持续淘汰旧块。调整前在同一时间窗口观察入口路径、请求体大小、状态码和每个目的端的读写差。重启前保存计数快照，避免把计数器归零解释为故障消失。

```promql
sum by(job, instance, url, status_code) (increase(vmagent_remotewrite_requests_total[5m]))
```

```promql
sum by(job, instance, url) (delta(vmagent_remotewrite_pending_data_bytes[10m]))
```

```promql
sum by(job, instance) (increase(vm_persistentqueue_bytes_dropped_total[5m]))
```

1. 对照每跳的代理配置和应用接收上限。一次修复为写入端点单独设置 `client_max_body_size 8m`。保留原鉴权、请求头、访问控制和代理目标，先执行 `nginx -t`，再平滑加载。只在确认真实路径后使用精确匹配。
2. 校验发送端 `-remoteWrite.maxBlockSize`、`-remoteWrite.queues` 与 `-remoteWrite.maxDiskUsagePerURL`。按峰值写入字节率乘最大中断秒数估算每个目的端所需空间，加上队列分段和磁盘余量。分开评估压缩前块大小和代理实际收到的字节。先复测入口，再决定并发及容量。
3. 2XX 增长只说明写入恢复。以同一队列的字节读速减写速估算净排空速率。结果大于零且持续稳定时，用待发字节除以净速率估算剩余秒数。出现持久队列丢弃、重启或队列路径变化时重新取样。队列丢弃字节不能换算成精确丢失样本数。
4. 将“当前写入恢复”“历史积压消化中”“历史数据已对齐”分别记录。收到 502 先查夜莺及其存储的维护窗口。若队列不降，检查带宽、远端写入容量、退避和最老未发送时间。保留现有持久目录，避免修改远写 URL 后误接空队列。恢复后检查当前与历史样本的时间差。
5. 单独检查监控链路自身可观测性。若唯一的远写出口失效，后端可能收不到该出口的故障指标。配合独立抓取或主机侧报警和预期目标清单，验证失联也能被发现。

## 告警与大屏交付

先确定目标业务组和数据源，在测试组导入 [远写](../../docker-compose/nightingale/monitoring/remote-write.json)、[AutoMQ](../../docker-compose/automq/monitoring/README.md) 与 [VictoriaLogs](../../docker-compose/victorialogs/monitoring/README.md) 对应资产。导入前导出现有版本，核对 UID、变量、标签、单位和时间窗口。选单实例、多实例、空结果逐项检查，再对照原始查询值。按目标环境写入对应数据源，不复制现场联系人或通知密钥。

按规则文件在夜莺配置 PromQL、持续时间、严重性、分组和恢复。用合成指标演练持续积压、短峰、413、无样本、计数器重置及恢复，核对告警历史和静默策略。外发通知只在已授权通道验证。异常时按原业务组恢复导出版本。记录各环境生效规则数量、告警去重与恢复时间，避免把现有告警一并关闭。
