# 从一次人工指令到下一次可复用的升级

在仓库根目录执行。Python 3.10+，先安装 `python3 -m pip install -r scripts/requirements-automq.txt`。工具只读取仓库、本地验收表或公开发布源。生产操作通过现场已有的部署入口执行。使用前读 [AGENTS.md](../../AGENTS.md) 和 [Agent 手册](../ai-agent-operations-guide.md)。

## 人工发起

```bash
python3 scripts/ops.py list
python3 scripts/ops.py plan upgrade
python3 scripts/ops.py check
python3 scripts/ops.py versions
python3 scripts/ops.py lessons 413
```

也可在 GitHub Actions 选择 **Review component versions → Run workflow**，在默认分支手动运行。结果保存在该次运行摘要中。脚本仅在 `versions` 时联网，`--json` 输出候选清单。来源请求失败返回 2，仍保留其他组件的结果。离线检查用 `check`。

| 读数 | Agent 下一步 |
|---|---|
| current | 只说明仓库基线与检索结果相同。另查实际版本、架构、运行中的镜像 ID 及补丁公告 |
| review | 阅读基线至候选间全部升级说明，标注影响的配置、数据格式、停机和回退条件 |
| other-series | 已经出现跨系列版本，先验证迁移与回退路径 |
| verify / unknown | 核对来源可用性、分页、版本规则、组件迁移和厂商公告，保留未核实状态 |

清单见[组件索引](lessons.md)。GitHub 默认取最近 100 条发布元数据，过滤 draft、prerelease、工具包及带 RC 等后缀的 tag，按数字版本比较。MySQL 查询 8.4 LTS 标签，必须复核正式发布说明。ClickHouse 跟随已验证系列，另显示检索到的最高正式版。Business Text 查 Grafana 插件目录。共享上游分别核对部署对象，例如 vmagent、vmauth 和 VictoriaMetrics。每个环境用 `grafana cli plugins ls` 补查保留的其他插件，逐个查签名和 Grafana 兼容矩阵。版本号只供初筛，另读上游安全公告、变更日志和已知降级限制。

## 只读建账

从期望清单出发，再补充实际发现的实例。每台机器按 Compose project、服务、工作目录和挂载识别所有者。检查同机第二套 Grafana、共享 VictoriaMetrics、系统服务、Docker、Kubernetes 和已退出的单次补采任务。共享组件要注明使用方。不可达主机保留在预期集合中，按已有授权中转入口复查。不要从成功连接的主机反推总数。

```bash
docker compose ls
docker ps --format '{{.Names}} {{.Image}} {{.Status}}'
docker inspect "$CONTAINER" --format '{{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.project.working_dir"}} {{.Image}} {{.RestartCount}} {{.State.OOMKilled}}'
kubectl config current-context
kubectl get ds,deploy,sts -A
kubectl get pods -A -o custom-columns='NS:.metadata.namespace,NAME:.metadata.name,IMAGES:.status.containerStatuses[*].imageID,READY:.status.containerStatuses[*].ready'
```

逐项核对镜像与容器内实际版本。盘点 Secret 引用、UID、插件目录、挂载权限、重启、队列、写入时效、资源、保留策略、告警规则和通知范围。保存升级前同时间窗的目标集合及原有异常。所有现场输出写入仓库外受控目录。Windows 主机另查服务对应程序路径、运行账户、PE 架构和系统版本。

## 最短中断的准备顺序

1. **预置。** 核对官方稳定版和架构，按精确 tag 拉取，记录来源索引、私库平台 digest、配置 ID 和归档 SHA-256。推送批准的镜像仓库，在所有实际节点预拉并验证。缺少直连时走受控中转，离线恢复核对镜像 ID。正式启动使用本地镜像。预编译配置、检查换行和挂载，核对预期差异。先在测试环境跑完整写查与回退。
2. **预演。** 在隔离网络、独立路径、回环端口使用副本验证。隔离实例关闭外部通知、业务采集和生产写入。已有数据用组件支持的快照或一致副本。在线预复制只缩短最终冻结时间。计算空间时包括候选副本、回退副本、积压与合并开销。同盘硬链接只适用于明确不可变的文件，活动元数据独立复制。
3. **切换。** 对每条写入链路测算可承受时长，按峰值字节速率、剩余队列及磁盘取较小预算。先验证下游，再逐组切换上游。共享宿主机依赖串行处理。用原 Compose 项目和文件，显式指定单项服务 `docker compose up -d --no-deps --pull never SERVICE`。旧 Compose 先核对兼容参数。记录停写、最终快照、服务开始响应、真实写入恢复和积压追平五个时刻。
4. **观察。** 每批至少观察 15 分钟，包含低流量或一个批次周期和有流量窗口。比较真实端到端样本、丢弃和失败增量、最新事件时间、队列斜率及历史查询。新出现错误、重启、丢弃、目标减少或持续不推进时暂停扩面。先定位故障层，保留分区边界，按下表恢复。
5. **清理。** 真实读写和恢复预演通过后，按本次创建的精确路径移除临时镜像包、隔离容器、网络、演练副本与冗余备份。保留一份有摘要、恢复命令、镜像和配套配置的回退点。确认没有活动挂载引用，校验回退点仍可读。禁止按名称模糊删除、全局 prune 或清空数据卷、对象、位点。

## 按组件执行

| 链路 | 放行条件 | 出错时第一步 |
|---|---|---|
| [Vector](../vector-064-upgrade.md) | 按节点比较 checkpoint 指纹、位点、错误、实际发送量和正文。低版本集群隔离验证 list/watch 和新 Pod 发现 | 暂停下一台，保留独立 state 与磁盘队列，按匹配配置恢复 |
| [VictoriaLogs](../../docker-compose/victorialogs/README.md) | 先查跨版本要求，副本新旧版本双向试读。验证历史固定窗口、最近正文、写入与丢弃增量 | 停写并保留失败现场，按旧二进制和一致性数据副本恢复 |
| [ClickHouse](../vector-clickhouse-gateway-runbook.md) | 读写分离账号。比较 DDL、分区、物化视图、TTL、异步写入、毫秒时间和历史查询。候选首次启动只用第二份数据 | 已写入新格式后同时恢复旧镜像和对应数据快照。检查队列重放和汇总重复 |
| [AutoMQ](../automq-log-buffer-runbook.md) | 验证专属临时对象的小文件、分片、下载摘要和删除。优雅停 Broker 后备份完整 KRaft，核对 leader、所有活跃组和端到端写入 | 监测生产者发送停滞，见下节。回退前核实对象与元数据一致性 |
| [Grafana 与目录](../ai-agent-operations-guide.md) | 先在新版外置只读插件目录实测签名、预加载和目录。最终停机备份 SQLite；验证真实字段查询、过滤和恢复 | 恢复旧 SQLite、配置、目录服务、镜像和插件挂载。单独导入大屏按 UID 恢复 |
| [MCP 与 vmauth](../../docker-compose/mcp-victorialogs/README.md) | 两环境独立验证未授权请求拒绝、初始化、五个只读工具、真实计数及租户边界 | 还原配对的代理与后端版本、鉴权文件并按挂载类型重建 |
| [夜莺与指标](monitoring.md) | 真实远写、历史样本、规则、告警恢复和每台采集程序版本对账 | 分别检查入口、代理队列、存储及依赖库，确认失败服务的回退范围 |

### Broker 重启后，先区分哪个环节停滞

在同一个观测窗口对齐以下数据。采集量为零时另发无敏感测试标记。

- 生产者输入增加、发送不变、磁盘队列增长，同时 Broker 的 lag 很低。检查外部通告地址、认证、分区 leader 和客户端元数据会话。仅处理确认停滞的客户端。先检查自动恢复探针是否已在执行。
- 分区末端增加，消费组提交位点不变。按组核对成员、协调器、分配、写入返回码和消费提交。逐副本优雅恢复，等重平衡结束并验证写入后处理下一台。避免同时重启整组。
- 消费者推进但统计偏高。先查切换窗口的重复键，再查相邻完整窗口。保留缺失和重复两份结果，确认范围和修订方案后才能补写或调整历史汇总。

下面的只读示例要求先核对目标表及字段，起止时间使用同一时区。结果表示多出的位点副本数。无位点表先复核请求 ID 唯一性，再按毫秒时间、域名、方法、路径、状态和请求 ID 分组查疑似重放。

```sql
SELECT toStartOfMinute(timestamp) AS minute,
       count() AS rows_seen,
       count() - uniqExact(tuple(source_topic, source_partition, source_offset)) AS repeated
FROM nginx_edge_access
WHERE timestamp >= {start:DateTime} AND timestamp < {end:DateTime}
GROUP BY minute ORDER BY minute
```

## 交接给下一个 Agent

将 [验收样例](../../ops/review.example.yaml) 复制到仓库外，每个环境一份。expected 在变更前冻结，observed 按实际验收填写。每个副本、服务或插件一个别名。只填写组件、数字版本和布尔值。ready 代表健康，functional 代表真实写查，continuity 代表窗口对账和积压验收，rollback 代表可用回退点。缺项、意外实例或版本落后均返回非零。不可达、保留旧版、积压未清和重复待核均单列。此命令核对填写的证据摘要，现场原始证据另存。

```bash
python3 scripts/ops.py review ops/review.example.yaml
python3 scripts/ops.py review /path/to/private/review.yaml
```

每次完成后从[复盘模板](../../.github/PULL_REQUEST_TEMPLATE.md)记录触发条件、判断依据、误判、恢复和后续验证。把可复现的规则写成合成用例，调整对应模板和操作手册。将通用经验加入 [lessons.yaml](../../ops/lessons.yaml)，通过 `python3 scripts/ops.py render` 生成索引。升级时一并维护 [components.yaml](../../ops/components.yaml) 和实际配置。执行 `python3 scripts/ops.py check` 与 `python3 scripts/check-docs.py`，PR 检查通过后合并并在主线复验，发布记录链接回手册。

### 录入一条经验

按 [经验文件](../../ops/lessons.yaml) 的一个完整条目准备独立 YAML，顶层只放一个新的英文短 ID。Agent 先将故障复现为合成测试，人工复核描述与脱敏结果后执行下列命令。脚本检查字段、组件和手册路径，追加记录并同步索引。相同内容重复执行可修复索引；同 ID 内容不同会停止，需显式审阅已有记录。工具只检查结构，禁止传入原始工单、日志或秘密文件。

分支中断后先检查 Git 差异；确认没有写入进程才可清理残留的 `ops/lessons.lock`。编辑已有条目后执行 `render`。

```bash
python3 scripts/ops.py record /path/to/reviewed-lesson.yaml
python3 scripts/ops.py check
git diff -- ops/lessons.yaml docs/operations/lessons.md
```
