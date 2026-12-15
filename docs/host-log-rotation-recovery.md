# 主机日志轮转漏读排查与恢复

当某个服务突然没日志，先按实例和文件拆开看。仍有一个副本在写就能掩盖另一个副本的中断。采集器进程正常、错误计数为零、消费者没有积压，都不能证明源文件已经读到。

## 从源头定界

1. 列出业务进程实际写入的文件、最近一周轮转归档、容器挂载和运行中的 Vector include、exclude。逐项对照项目、服务和实例。共享盘只设一个所有者。中间件内部诊断、缓存、账号清单和业务日志分开确认。
2. 固定时区、开始时间和不包含的结束时间。用日志头统计 Java 多行事件，用单行统计访问日志。按文件最早与最晚事件时间查询，隔离没有业务时间的记录。时间范围较大时分片。
3. 对照应用文件大小及修改时间、打开句柄、checkpoint 的设备号、inode、position 和 Vector 启动日志。轮转压缩释放 inode 后，新文件可能复用旧 inode，旧位置会超过新文件末尾。此时重启也可能再次跳过新文件前段。
4. 对照采集端错误、丢弃、确认发送、磁盘缓冲、消费者分区 committed/end offset、写入拒收与入库时效。若源已追平但后端延迟，再转入[延迟手册](vector-victorialogs-latency-runbook.md)。

在 Linux 主机上使用 Python 3 运行只读采样。使用采集器容器内看到的明确日志根目录，传入宿主机上的 Vector 进程 PID。

~~~bash
pid=$(docker inspect --format '{{.State.Pid}}' vector-host-logs)
python3 scripts/audit-host-file-offsets.py "$pid" /data/example/logs --seconds 15
~~~

退出码 0 表示两次都有可比句柄且未命中异常，1 表示需要复查，2 表示没有可比句柄或参数无效。工具不读取日志正文，输出中仍包含本机路径。两次采样中位置都超过文件末尾时重点核实旧指纹。文件增长但读位置未动时也要检查背压。工具不覆盖未打开文件、已关闭的历史文件和下游持久化。

## 选择指纹

默认沿用 device_and_inode。只有首行完整、稳定且能区分不同轮转代次时，才在 inventory 的对应 files 条目上配置 fingerprint_strategy 为 checksum。按实际镜像计算指纹并验证唯一性。首行相同的 JSON 包装、空行或固定标题会造成内容指纹碰撞。

同目录混合多种格式时，只拆出已验证的文件。如下示例仅将队列文件交给独立的 queue_rotating 来源。原来源自动排除相同 glob，两个输入共用原有 identify、脱敏、标签与分区规则。

~~~yaml
hostname: example-node
project: example
files:
  - id: queue
    service: example
    format: php
    mounts: [/data/example/logs]
    include: ['/data/example/logs/**/*.log']
    checksum_include: ['/data/example/logs/**/*_queue_cli.log']
~~~

生成器只生成候选配置。不要使用初次迁移的 --initial-tail，也不要直接在已有 state 上切换指纹。实际挂载、额外 Nginx 解析、内存额度和镜像必须按现场配置复核。

## 安全迁移与补采

1. 先备份配置、镜像标识、挂载、清单和校验和。用同一镜像在隔离目录验证新指纹，不接生产 sink。检查所有待迁移文件的首行唯一性以及新旧 glob 是否交叉。
2. 逐台优雅停止采集器，保存最终 checkpoint 和缓冲状态，复核 inode、首行与文件大小。将已确认读取位置按文件一一映射到新指纹。已补采文件要先核对冻结副本摘要及独立确认位置。出现歧义就停止迁移，恢复原配置。严禁批量清空 state 或统一写 EOF。
3. 仅当证实新一代文件从未入库时才从开头读取。已局部入库时按原文件字节偏移和完整事件边界分段，复核前后两条记录。按[历史补采手册](host-log-history-backfill-runbook.md)使用冻结副本、独立 state 和有限资源。中段切片要把起始字节加回 source_offset。保留原始时间、路径和脱敏规则，为补采标记独立批次。
4. 核对实时与历史互不重叠，再分批回放。对照容器 OOM、峰值内存和积压，按 VECTOR_MEM_LIMIT 校验 Compose 实际展开结果。若有 OOM，复核出错时间附近的缺口和重复，不能仅凭重启后恢复就结束。
5. 用相同窗口按实例、文件和轮转代次对账。时间和偏移组合可辅助识别重复，跨文件和跨代次不能当作全局唯一键。抽样检索脱敏后的正文，确认消费进度、实时延迟及下一轮自然轮转。停止一次性任务并保留完成记录。不要自动删除疑似重复日志。

~~~logsql
_time:15m project:="example" | stats by(instance,service,file,time_source) count() rows, max(_time) last, count_uniq(_time,source_offset) distinct_positions
~~~

## 预防

将持续有流量的关键服务按预期实例建立无数据检查，低频服务结合源文件最近写入判断。业务错误告警与采集断流告警分开。支付处理中、用户取消、埋点失败、网关请求失败和权益未到账需要不同证据。重试按请求或订单去重，不能从回调次数推断支付损失。
