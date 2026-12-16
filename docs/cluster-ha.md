# VictoriaLogs 集群与跨可用区高可用

旧集群跨版本升级还要检查[官方变更日志](https://docs.victoriametrics.com/victorialogs/changelog/)。从 `v1.38.0` 至 `v1.50.0` 跨过 `v1.52.0` 时，先让全部 vlstorage 升到 `v1.51.1`，再让全部 vlselect 升到 `v1.51.1`，然后继续。只在所有节点确认兼容后恢复读流量。

[路线选择](log-pipeline-selection.md) · [双集群实验](../docker-compose/victorialogs/cluster-lab/README.md) · [容量预算](capacity-planning.md) · [访问分析](access-analytics.md)

**先确定故障时必须保住什么。** 日志持续写入、历史查询完整、机房整体失效后可接管，是三个不同目标。库存单机配置、本文的生产参考拓扑和本地实验有不同边界。生产方案需要你自己的网络、证书、跨区存储、负载均衡、身份和演练记录。

## 1. 按故障目标选部署

| 需求 | 参考起点 | 单点与代价 |
|---|---|---|
| 一台主机能满足压测，维护可短暂停查 | 单机 VictoriaLogs、独立数据盘、异地备份、Vector 磁盘缓冲 | 恢复速度受备份与重放窗口约束 |
| 容量或吞吐超单机，允许个别节点维护时暂时查不全 | 一个集群，独立的 2 个 vlinsert、2 个 vlselect、至少 3 个 vlstorage | 分片不自动产生跨节点副本，单分片不可用时严格查询会失败 |
| 要求单区故障后仍能查到完整历史 | 两个独立的完整副本 A/B，写入复制、读取选一侧、异地备份 | 两边都要承担完整写入和查询，按两份数据和跨区流量计费 |
| 规模尚小、可用性要求高 | 两台分区独立的单机 VictoriaLogs 作为 A/B，沿用同样复制与读切换机制 | 无需为获得两份数据先引入多分片集群 |

节点数是压测起点。**一个集群的三个存储节点只存一份分片数据。** 加 Kafka 或 AutoMQ 延长重放时间，无法让已有分片在另一台机器自动可查。要求同步零丢失、跨区强一致的场景，本文的异步复制方案不能直接承诺该目标。

## 2. 两个完整副本的部署图

```mermaid
flowchart TB
    source[Vector 或原文消费组] --> write[双入口内网 LB · TLS 与鉴权]
    write --> agent[vlagent 池 · 每实例独立持久队列]
    agent -->|完整副本 A| wa
    agent -->|完整副本 B| wb
    subgraph A[故障域 A]
      wa[写入 LB · vlinsert × 2] --> sa[(vlstorage 分片 A1 / A2 / A3)]
      ra[查询 LB · vlselect × 2] --> sa
    end
    subgraph B[故障域 B]
      wb[写入 LB · vlinsert × 2] --> sb[(vlstorage 分片 B1 / B2 / B3)]
      rb[查询 LB · vlselect × 2] --> sb
    end
    g[Grafana 多实例 / 只读客户端] --> proxy[双入口 · vmauth 池]
    proxy -->|优先 A| ra
    proxy -.->|A 不可用时改查 B| rb
    sa --> backup[(隔离的备份库)]
    sb --> backup
```

- 每个事件只发给 **一个** 健康的 vlagent，由它向 A、B 各发一份。不要让上游把同一事件同时交给池内所有实例。每个目标 URL 应指向该副本内部的写入负载均衡，不能把同一集群的两台 vlinsert 当作两个复制目标。
- 两条远端队列分别持久化。每个实例有独占 PVC 或数据目录、终止宽限时间和可重新挂载的卷。滚动时先停止新流量、核对积压、保留队列。丢失整台 agent 及其卷时，未投递数据仍可能丢失。只在已确认的时间段、幂等策略和剩余重放窗口内从上游补发。
- Grafana 客户端每次完整查询只选一个副本。跨 A/B 合并结果会重复计数。两个集群之间没有读写仲裁，也没有自动回填已失去的磁盘数据。`first_available` 只能识别请求失败，HTTP 200 的落后副本必须由健康门禁摘除。
- `-storageNode` 只列同一副本内全部存储实例的独立 DNS 名称。不能把存储实例藏在一个随机分流的 Service 后面，否则查询无法遍历全部分片。分片间使用独立磁盘和持久身份；禁止同时写同一目录。

## 3. 生产布置与参数

| 组件 | 每个故障域建议 | 身份、持久化和资源边界 |
|---|---|---|
| 入口及鉴权 | 至少两个可用入口，健康检查和证书独立 | 仅内网 TLS，读写身份分离，按主体覆盖租户，限制路径、并发、时长与请求体 |
| vlagent | 每区至少一个，另一侧能接全量 | 每实例有盘，逐远端告警积压、丢弃和磁盘，卷故障需有上游补采方案 |
| vlinsert / vlselect | 两类各 2 个，按负载增减 | Deployment、跨主机反亲和，分别限制 CPU、内存、并发和排队 |
| vlstorage | 每副本从 3 分片验证 N−1 | StatefulSet 或稳定主机名，每分片一个卷，保留空闲空间，监控磁盘吞吐与合并 |
| Grafana | 至少 2 个实例，前置 LB | 相同版本、插件、provisioning、密钥和对外 URL，共享高可用 PostgreSQL 或 MySQL。禁止多实例共享 SQLite 文件 |
| 监控 | 独立故障域探测 A、B 和公共入口 | 指标存储、告警通知和外部探针不可只依赖被监控的 VL 读路径 |

按服务和站点分别配置以下参数。下例使用示例 DNS，生产镜像从受控镜像仓库按精确版本与 digest 发布。`vlinsert`、`vlselect`、`vlstorage` 使用同一个 `victoria-logs` 二进制。B 侧换成 B 的存储清单。每台 storage 自己设置保留期。

```bash
# A 侧的每台 vlstorage。这里不传 -storageNode。
victoria-logs-prod -httpListenAddr=:9428 -storageDataPath=/srv/vl/data -retentionPeriod=180d

# A 侧两个写入实例。每行代表单独的角色，部署到不同进程。
NODES=a1.example.internal:9428,a2.example.internal:9428,a3.example.internal:9428
victoria-logs-prod -httpListenAddr=:9428 -storageNode="$NODES" -select.disable
victoria-logs-prod -httpListenAddr=:9428 -storageNode="$NODES" -insert.disable

# 两个 URL 对应两个独立完整副本。入口证书、租户映射和 mTLS 由网关管理。
vlagent-prod -httpListenAddr=:9428 \
  -remoteWrite.url=https://ingest-a.example.internal/insert/native \
  -remoteWrite.url=https://ingest-b.example.internal/insert/native \
  -remoteWrite.tmpDataPath=/srv/vlagent/queue \
  -remoteWrite.maxDiskUsagePerURL=50GB,50GB
```

`50GB` 为算例。达到每 URL 限额时 vlagent 会丢弃最旧缓冲数据，必须在满盘前告警。对于直接走原文排障链路的 Gateway，可将受控 VictoriaLogs 写入口指向该复制层。结构化事件继续走自己的 ClickHouse 链路。若经 AutoMQ 读取应用日志，消费组只投递一次到复制入口。先对具体协议验收 `message`、`_msg`、时间戳、流字段和租户，再放量。

### 网络和租户

| 发起方 | 目标 | 仅放行 |
|---|---|---|
| 可信 Vector、consumer | 写入口 | 实际 sink 使用的写协议，例如 `/insert/loki/api/v1/push` |
| 复制层 | 各区写 LB | `/insert/native`，限定复制身份 |
| 查询鉴权层 | 各区读 LB | Grafana 数据源需要的查询路径。MCP 另用仓库更窄的五类白名单 |
| insert 与 select | 同区 storage | 私网 TCP 9428 的内部 RPC，按版本控制网络策略 |
| 监控和管理网 | 组件 | 单独授权的指标和运维接口，不能与客户端凭据共用 |

生产读入口采用受认证的 vmauth 用户。下面是**单个用户的配置片段**，使用独立的密钥注入与租户映射，不得把示例租户用于多项目共享。对不同租户重复创建独立身份。完整 datasource 功能需要结合实际 Grafana 请求补齐白名单，禁止给读者开放整个 API。只重试只读请求，写入超时后无条件重发可能重复。

```yaml
users:
  - bearer_token: "%{READ_TOKEN}"
    url_map:
      - src_paths: ["/select/logsql/(query|hits|stats_query|stats_query_range|field_names|field_values)"]
        url_prefix: ["https://read-a.example.internal", "https://read-b.example.internal"]
        headers: ["AccountID: 100", "ProjectID: 1"]
        load_balancing_policy: first_available
        retry_status_codes: [502, 503, 504]
```

用 `-dryRun` 和目标版本验证认证配置。客户端写入租户也必须由可信网关指定。测试不同租户相同事件 ID 的隔离，主动发送冲突的租户 Header 验证被覆盖。对外拒绝内部路径、指标、管理和写 API。MCP 生产和测试继续使用独立实例与只读入口，见 [MCP 手册](../docker-compose/mcp-victorialogs/README.md)。

## 4. 迁移与扩容次序

1. **先测单机极限**。记录每分钟输入字节、峰值、端到端延迟、查询 P95、磁盘余量和积压清空时间。将可接受的数据缺口、可用时间和恢复时长写入变更单。先排除标签爆炸、查询无时间边界和非必要日志。
2. **保留旧实例**。保存配置、镜像摘要、每个存储节点的可恢复备份和分区范围，做一次异机恢复。单机 VictoriaLogs 可以作为第一个 vlstorage 接入，先只让候选 vlselect 查旧节点并对账。保留原 URL 作回退。
3. **扩读再扩写**。新增空存储时先让全部读实例看到它，探针通过后再给写实例添加节点。历史分区不会自行重均衡。不要通过移除旧分片来“扩容”。缩容时先移出写清单，保留在读清单直至迁移或过期，核对逐日计数后再下线。
4. **建立第二个完整副本**。选择同一 UTC 边界，启动受控双写，记录每个副本开始接受的数据范围。从一致性备份恢复已关闭的历史日分区。开放的当日分区改用明确左闭右开时间段回放和对账。禁止把含重复时间范围的备份直接覆盖正在写入的目录。不能验证历史完整性前，B 不进入正式读池。
5. **逐租户灰度**。按租户、服务、时间桶比较事件数、样本 ID、最早和最晚时间、错误样本、延迟。预留索引可见延迟，考虑合法重复和迟到事件。切换前保持同一文件所有者、source ID 和 checkpoint。每阶段结束保留旧配置、切点和回退指令。
6. **验证单区承载能力**。停用测试环境的一侧读写，持续产生带唯一 ID 的日志，观察另一侧吞吐、丢弃、资源峰值和恢复后排空时间。读入口回切需要两边队列收敛、历史查询一致和连续探针通过。
7. **回退**。先从读池摘除异常副本，保留健康一侧。若需撤销新写入口，将流量切回已经包含最新数据的目标，保留新旧队列直到确认边界。不要把已分散到多节点的新数据当成仍全部留在旧单机。镜像降级先确认磁盘格式兼容，必要时使用升级前副本并重放增量。

## 5. 故障手册

| 演练或故障 | 预期与动作 | 允许回切的证据 |
|---|---|---|
| A 的一个存储节点不可达 | A 剩余节点可接写入，严格查询可能 502。读入口只查完整的 B | A 所有节点可用，历史与最新探针同时命中 |
| A 写入中断，读取仍返回 200 | 主动把 A 移出读池。检查逐目标队列和最近时间，避免读旧数据 | 修复 A 写入，保留读隔离，通过独立 canary 核对后再放开 |
| A 整区失联 | 客户端只访问 B 所在入口，存活的复制层缓冲 A 的缺口 | 确认 A 卷、上游积压、备份及回放范围，禁止自动抢回主读 |
| 复制队列接近上限 | 计算剩余分钟，优先恢复远端与限流低价值数据，保留磁盘和告警证据 | `drain rate > arrival rate` 且缺口核验完毕 |
| 磁盘永久损坏 | 从独立备份或健康副本恢复，按时间分段对账 | 用隔离恢复实例检查跨日窗口、租户和检索样本 |
| 查询超时、版本不兼容 | 先隔离单侧，检查 RPC 路径、错误码、超时和队列。不要用部分响应伪装成功 | 验证严格查询、Grafana、LogsQL hits 和字段列表 |

严格报表保留默认完整查询策略。若在专用排障入口选择允许部分响应，必须明确标识数据缺口。部分响应可能是 HTTP 200，不能再靠 502 触发读切换。备份应有独立账号、保留期和不可变保护。复制无法防止两侧同步收到错误操作。

## 6. AutoMQ、ClickHouse、Grafana 和指标链路

- **AutoMQ**。仓库单 Broker Compose 仅供受控场景。规划至少三个独立 Controller/Broker 节点，分散到三个故障域或为仲裁提供独立第三域。分别演练 Controller 少数派失效、Broker 重启、对象存储不可达和单消费组重平衡。两个区按 2+1 摆放三个投票节点时，失去多数所在区不能继续承诺仲裁可用。确认部署版本的 WAL、数据桶、权限、加密、吞吐、跨区策略和采集端磁盘预算。对象存储不可用时不能依赖 Broker 数量兜底。保留期内才有 offset 重放能力。
- **ClickHouse**。先压测 1 分片 × 2 副本，容量不足再验证多分片。三个 ClickHouse Keeper 投票成员跨故障域独立布置。明细和三层聚合目标都用本地复制表，按分片与副本配置唯一路径和宏。增量物化视图连接本地表，写入一个副本，查询用 Distributed 覆盖分片，禁止同时向各副本重复发送同一事件。测试副本延迟、写入 quorum 与失败重试、MV 授权、`system.replicas` 和 `system.replication_queue`。跨分片合并去重和分位数状态，不能相加各分片独立 IP 或平均 P99。仓库 SQL 是单实例版，不能原样复制成集群 DDL。
- **Grafana**。双实例连接同一个 HA 数据库，密钥、会话策略和离线插件摘要一致。单一来源发布大屏定义。独立验证告警 HA 和通知去重，避免每个副本都发送一轮通知。恢复测试必须覆盖 Dashboard、datasource、权限和密钥。
- **VictoriaMetrics 指标集群**。采集由 vmagent 负责，后端为 vminsert、vmstorage、vmselect，和 VictoriaLogs 是两套协议。若采用双副本指标，按官方 VM 文档评估至少 `2 × 副本因子 − 1` 个存储节点、读写两侧 `-replicationFactor` 和查询去重。双 vmagent 抓取同一目标时还要匹配实际抓取间隔和标签。不要把 VM 的副本因子参数复制给 VictoriaLogs。告警链路需独立验证规则计算、通知和恢复。

## 7. 官方文档与版本差异

2026-12-16 核对官方稳定发行。实验锁定 VictoriaLogs 与 vlagent `v1.56.0`、vmauth `v1.158.0`。单机及 MCP 的原有固定版本仍按相应目录发布，升级分开验收。

- [VictoriaLogs 集群、HA、复制与扩缩容](https://docs.victoriametrics.com/victorialogs/cluster/) · [vlagent 缓冲](https://docs.victoriametrics.com/victorialogs/vlagent/) · [vmauth 路由](https://docs.victoriametrics.com/victoriametrics/vmauth/)
- [VictoriaLogs v1.56.0](https://github.com/VictoriaMetrics/VictoriaLogs/releases/tag/v1.56.0) 同时支持新 `/internal/rpc/*` 与旧内部路径。滚动升级时核对网络策略、反代与 `path` 标签。慢查询字段 `executionDuration` 改为 `duration`，`waitDuration` 已移除。先更新解析和告警再切版本。单侧升级时先摘读，逐节点验证，不假设不同版本内部 RPC 永远兼容。
- [VictoriaMetrics v1.158.0](https://github.com/VictoriaMetrics/VictoriaMetrics/releases/tag/v1.158.0) · [VM 指标集群复制](https://docs.victoriametrics.com/victoriametrics/cluster-victoriametrics/#replication-and-data-safety) · [vmagent](https://docs.victoriametrics.com/victoriametrics/vmagent/)
- [Grafana HA](https://grafana.com/docs/grafana/latest/setup-grafana/set-up-for-high-availability/) · [ClickHouse 复制](https://clickhouse.com/docs/engines/table-engines/mergetree-family/replication) · [AutoMQ 官方文档](https://docs.automq.com/)
