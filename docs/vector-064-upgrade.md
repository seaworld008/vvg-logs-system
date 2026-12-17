# Vector 0.64.0 跨版本升级与验收

适用于主机 Compose、Docker CRI 与 containerd 上的直写和 AutoMQ 链路。升级前按[链路索引](log-pipeline-selection.md)盘点每个运行实例。把主机采集、Kubernetes DaemonSet、独立消费者和同一主机上的多套 Compose 都列入清单。已退出的一次性补采容器只归档。每条链路分别记录旧版本、部署源、负责节点、持久目录和验收结果。

## 先处理兼容性

| 变化 | 升级前检查 |
|---|---|
| [0.59 Kubernetes API 绑定](https://vector.dev/releases/0.59.0/#breaking-changes) | 新绑定基于 Kubernetes 1.32。对旧集群先用受限测试命名空间验证 API 连接、list/watch、新 Pod 日志、标签、轮转和删除。单次实测只覆盖当时的集群版本和权限 |
| [0.62 插值顺序](https://vector.dev/releases/0.62.0/#breaking-changes) | 解析配置后再插入变量和 SECRET 值。对依赖变量拼装 YAML 结构的配置先展开成完整键值。逐项核对布尔、数字、端点和密钥字节 |
| [0.64 配置移除项](https://vector.dev/releases/0.64.0/#breaking-changes) | 将 sink 的健康检查及确认策略写成对象，如 `healthcheck: {enabled: false}` 和 `acknowledgements: {enabled: true}`。按下游确认策略检查 file、kubernetes_logs 和 Kafka 旧 source 上的确认字段，逐条复核最终行为 |
| [0.64 性能和修复](https://vector.dev/releases/0.64.0/#performance-improvements) | JSON 解码、事件大小计算和 TLS 客户端有优化。磁盘缓冲读取和停机行为也有修复。按相同输入、并发、预热时间及版本比较 CPU、RSS、队列和延迟，分开记录资源上限变更 |

逐个核对跨越的次版本，特别是 [0.60](https://vector.dev/releases/0.60.0/)、[0.61](https://vector.dev/releases/0.61.0/) 和 [0.63](https://vector.dev/releases/0.63.0/)。官方建议逐个次版本升级。跨多个版本前先隔离验证旧配置、位点和队列副本。

### 单行目录密钥

验证时曾遇到同一采集器中一个 Kafka sink 能正常发送，另一个出现 SASL 失败。另一个消费者读取 ClickHouse 用户名和密码后收到 HTTP 403。两处凭据文件都有工具附加的尾换行。修正后逐个 sink 复查发送计数、队列和实际写入。

- 针对约定为单行的文件逐个检查 CR、LF、空文件和权限。核对 Kafka 各身份、ClickHouse 用户名与密码，包括 Kubernetes Secret 挂载后实际文件。凭据内容只在目标机处理，关闭命令跟踪。
- 由可信密钥源按原字节发放。需要写单行文件时使用 `printf '%s'` 并设置 0600。确认换行由工具附加后再修正，避免对合法空格或多行密钥做通用 trim。已有文件、生成脚本及重部署来源一起核对。
- 静态编译后以隔离副本验证真实认证。分别确认 Kafka 元数据与读写权限、目标库写入权限、搜索租户和协议。健康检查关闭时仍要查下游的新事件。

以下检查在受控目录执行，只返回文件序号。把位置参数设置为本次要检查的单行密钥路径。

```bash
set -eu
test "$#" -gt 0
i=0
for file in "$@"; do
  i=$((i+1))
  if ! test -f "$file" || ! test -s "$file" || ! test -r "$file" ||
     [ "$(LC_ALL=C tr -cd '\r\n' < "$file" | wc -c)" -ne 0 ]; then
    printf 'Check single-line secret #%s\n' "$i" >&2
    exit 1
  fi
done
```

## 发布与回退

1. 从[正式版本](https://github.com/vectordotdev/vector/releases/tag/v0.64.0)选择匹配节点架构的 Alpine 镜像。按[镜像发布步骤](vector-victorialogs-latency-runbook.md)同步 Harbor 和 SWR。分别记录上游索引摘要、私库平台 manifest 摘要和镜像配置 ID。私库重新打包后使用该仓库实际返回的摘要。逐节点预拉，执行 `vector --version`。离线节点额外核对归档 SHA-256 和加载后的镜像 ID。
2. 归档当前 Compose、环境文件、Vector 配置、工作负载、ConfigMap、挂载及校验和。保留旧镜像和持久目录。对比运行配置与清单，按原节点、source ID、fingerprint 和 sink ID 复用位点与队列。读取在线 checkpoint 只作比对，冷备份须先停对应写入者。
3. 用候选镜像执行 `vector validate --no-environment /etc/vector/vector.yaml`。用目标机 Compose 展开配置，核对服务名、网络和资源限制。Kubernetes 做服务端 dry-run，先准备版本化配置并比较摘要。一个节点只允许一个采集者使用该目录。隔离验证用独立 state 和测试输出。
4. 测试先行。生产按消费组和节点逐个更新。Compose 明确指定项目和服务，用 `up -d --no-deps` 限定范围。DaemonSet 需要人工控制每个切点时，可暂用 OnDelete，按 Pod UID 逐个优雅驱逐，每个副本验证通过后再继续。结束后恢复原滚动策略，核对控制器、配置管理机和挂载哈希。
5. 任一副本认证失败、位点回退、队列持续增长或下游写入失败时暂停扩面。保存故障起止时刻及分区边界。恢复配套配置与凭据，确认旧进程能够读取当前缓冲格式后再切回旧镜像。保留待排空的缓冲和消费组进度，禁止直接复位 offset 或重新初始化 EOF。

## 如何判断完整性

- 连续观察至少 15 分钟。对比输入和确认发送的增量、拒绝与错误、各 Kafka 分区提交位点、积压、盘上队列、最新事件时刻、重启和 OOM。按实际 exporter 标签核对 `component_id` 和 `topic_id`。同一 Topic 有多组时另用 Broker 记录区分 group。
- 以固定的左闭右开窗口对账。先等延迟写入收敛。对每个活跃分区按时间取开始和结束 offset，以指定分区、指定起点、关闭自动提交的独立读取者核对范围。计入空洞、事务和边界误差，禁止移动生产组进度。
- 明细含 Topic、分区和 offset 时优先按三元组核对。仅有 Trace 时先验证非空和唯一性，按时间放宽目标查询范围，比较请求 ID 的哈希和各自出现次数。重复 ID 需结合事件时间和业务字段复核。只输出聚合结果。
- 对 HTTP 403 或 dropped 计数先比较源和落库，再决定是否补采。对已确认缺失的记录单独回放并复核明细与汇总，避免整段重复写入。VictoriaLogs 同时验收正文可检索。
- 内存告警时并排看容器 working set、RSS、文件缓存、匿名大页和 Kafka 队列。提高上限会直接改变百分比。结合[内存与恢复手册](vector-memory-and-recovery-runbook.md)检查节点可调度容量与长期峰值，记录滚动前后绝对值。
